#include <g7/core/BuildInfo.hpp>
#include <g7/core/Config.hpp>
#include <g7/core/FileSystem.hpp>
#include <g7/core/Log.hpp>
#include <g7/editor/Editor.hpp>
#include <g7/perf/PerfRun.hpp>
#include <g7/platform/CrashHandler.hpp>
#include <g7/platform/GpuPreference.hpp>
#include <g7/platform/Paths.hpp>
#include <g7/runtime/Engine.hpp>
#include <g7/walk/Autopilot.hpp>

#include <algorithm>
#include <cctype>
#include <charconv>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <format>
#include <limits>
#include <optional>
#include <string>
#include <string_view>
#include <system_error>
#include <vector>

// Run on the dedicated GPU of dual-GPU laptops (see GpuPreference.hpp).
G7_REQUEST_HIGH_PERFORMANCE_GPU();

namespace
{
/// Perf scenarios (--perf): world, resolution (docs/modules/perf.md, decision 1) and the scenario file.
constexpr const char* kPerfWorld = "worlds/leonberg/leonberg.g7world";
constexpr g7::u32 kPerfWidth = 1600;
constexpr g7::u32 kPerfHeight = 900;
constexpr const char* kPerfFile = "data/perf.toml";
constexpr const char* kUsage = R"(Usage: gothar [options]

  --help, -h              show this help and exit
  --version               print the version and build (git hash) and exit
  --verbose               debug log level
  --smoke-test            10 frames headless with a fixed frame time, then exit (CI)
  --frames=N              exit after N frames (also with a window)
  --max-fps=N             cap the frame rate (0 = unlimited)
  --fullscreen            borderless fullscreen at desktop resolution
  --no-render             window without OpenGL
  --world=<path>          load a .g7world (VFS path or file on disk)
  --start=<name>          start point of the world
  --time=HH:MM            game time at start
  --weather=<state>       weather state at start (data/weather.toml: klar, regen, gewitter ...)
  --exec=<lua>            console line run after start (repeatable), e.g. --exec=camp_people()
  --cam=x,y,z             free camera at this point (m); with a player: fly mode
  --yaw=deg --pitch=deg   view direction (yaw 0 = along -Z, positive left; pitch positive up)
  --fly                   fly mode: free camera (WASD, mouse, wheel = speed), the player waits
  --player=x,y,z          put the player's feet there (--yaw turns it)
                          F6 in the game copies the current view as these options
  --save-world=<file>     save the loaded world or test scene as .g7world
  --crash-dir=<dir>       where crash reports go (default: crashes in the user folder)
  --user-dir=<dir>        the user folder (saves, config, crash reports) instead of the system's
  --editor                editor mode (simulation paused)
  --scene=<path>          load a test scene (TOML)
  --viewpoint=N           start at viewpoint N of the scene
  --view-mesh=<path>      show a model (.gltf/.glb/.g7mesh) at the origin
  --benchmark             visit every viewpoint, log frame times, exit
  --perf=<names>          perf scenarios of data/perf.toml (markt,gasse,... or all) at 1600x900: frame
                          times, zones, GPU passes and stats as perf_<name>.json, then exit (default
                          world Leonberg)
  --perf-out=<dir>        where --perf writes its reports (default: perf)
  --perf-size=WxH         window size of --perf (default 1600x900); --fullscreen measures at the desktop
                          resolution instead
  --screenshot=<file.png> save the last frame (with --frames or --benchmark)
  --ui-sample             draw the game UI's sample page (text roles, frames, bars) over the scene
  --no-menu               without --world: no main menu, an empty window (development)
  --lod=auto|0|1|2        level of detail of static models: by distance (default) or forced (test images)
  --no-ground             no ground plate under the model or scene
  --no-sun                no sunlight
  --walk=<route.json>     autopilot: the player runs the route, then the game exits (with --world)
  --walk-out=<dir>        where the autopilot writes walk.jsonl, walk_summary.json and screenshots
  --script-api=<file.md>  write the Lua API reference (docs/script-api.md) and exit, headless
  --set key=value         override a setting of engine.toml for this run (repeatable), e.g.
                          --set render.bloom=false; the value is TOML (true, 0.5, "text"; plain words are text)
  --no-user-config        neither read nor write the user config (%APPDATA%\Gothar\Gothar\config.toml):
                          test runs and screenshots leave it alone
  --fixed-step            every frame advances the game by exactly 1/60 s and the random numbers are fixed:
                          two runs with --frames=N show the same moment (screenshots to compare)

Details: docs/05-build.md
)";

struct CommandLine
{
    bool help = false;
    bool version = false;
    bool smokeTest = false;
    bool fullscreen = false;
    bool noRender = false;
    bool noSun = false;
    bool noGround = false;
    std::string viewMesh;
    std::string scene;
    std::string world;
    std::string saveWorld;
    std::string crashDir; ///< --crash-dir: where crash reports go (default: the user folder's crashes)
    std::string userDir;  ///< --user-dir: the user folder (saves, config, crashes) instead of the system's
    std::string start;
    std::string time;
    std::string weather; // --weather (M17 E1)
    std::vector<std::string> exec;
    std::string screenshot;
    bool benchmark = false;
    std::string perf;
    std::string perfOut;
    g7::u32 perfWidth = kPerfWidth; ///< --perf-size
    g7::u32 perfHeight = kPerfHeight;
    bool uiSample = false;
    bool noMenu = false;
    int lod = -1; // --lod: -1 = auto
    bool editor = false;
    std::string walk;
    std::string walkOut;
    std::optional<g7::u32> viewpoint;
    std::optional<g7::u64> frames;
    std::optional<g7::u64> maxFps;
    g7::StartView view;
    std::string scriptApi;
    g7::Config overrides; ///< --set key=value
    bool noUserConfig = false;
    bool fixedStep = false;
};

/// One --set: `key=value` as a TOML line ("render.bloom = false"); a value TOML does not read becomes a
/// string.
g7::Result<g7::Config> parseSetting(std::string_view setting)
{
    const auto equals = setting.find('=');
    const std::string_view key = setting.substr(0, equals);
    const bool keyOk =
        !key.empty() &&
        std::ranges::all_of(key, [](char c)
                            { return std::isalnum(static_cast<unsigned char>(c)) || c == '_' || c == '.'; });
    if (equals == std::string_view::npos || !keyOk)
    {
        return g7::Error{std::format("--set needs key=value (e.g. render.bloom=false), not '{}'", setting)};
    }
    const std::string_view value = setting.substr(equals + 1);
    if (auto parsed = g7::Config::parse(std::format("{} = {}\n", key, value), "--set"))
    {
        return parsed;
    }
    std::string quoted;
    for (const char c : value)
    {
        quoted += c == '"' || c == '\\' ? std::string("\\") + c : std::string(1, c);
    }
    return g7::Config::parse(std::format("{} = \"{}\"\n", key, quoted), "--set");
}

std::optional<CommandLine> parseCommandLine(int argc, char** argv)
{
    CommandLine cli;
    for (int i = 1; i < argc; ++i)
    {
        const std::string_view arg = argv[i];
        if (arg == "--version")
        {
            cli.version = true;
        }
        else if (arg == "--help" || arg == "-h" || arg == "/?")
        {
            cli.help = true;
        }
        else if (arg == "--verbose")
        {
            g7::log::setMinLevel(g7::log::Level::Debug);
        }
        else if (arg == "--smoke-test")
        {
            cli.smokeTest = true;
        }
        else if (arg == "--no-ground")
        {
            cli.noGround = true;
        }
        else if (arg == "--no-sun")
        {
            cli.noSun = true;
        }
        else if (arg == "--no-render")
        {
            cli.noRender = true;
        }
        else if (arg.starts_with("--world="))
        {
            cli.world = std::string(arg.substr(8));
        }
        else if (arg.starts_with("--user-dir="))
        {
            cli.userDir = std::string(arg.substr(11));
        }
        else if (arg.starts_with("--crash-dir="))
        {
            cli.crashDir = std::string(arg.substr(12));
        }
        else if (arg.starts_with("--save-world="))
        {
            cli.saveWorld = std::string(arg.substr(13));
        }
        else if (arg.starts_with("--start="))
        {
            cli.start = std::string(arg.substr(8));
        }
        else if (arg.starts_with("--time="))
        {
            cli.time = std::string(arg.substr(7));
        }
        else if (arg.starts_with("--weather="))
        {
            cli.weather = std::string(arg.substr(10));
        }
        else if (arg.starts_with("--exec="))
        {
            cli.exec.emplace_back(arg.substr(7));
        }
        else if (arg.starts_with("--scene="))
        {
            cli.scene = std::string(arg.substr(8));
        }
        else if (arg.starts_with("--screenshot="))
        {
            cli.screenshot = std::string(arg.substr(13));
        }
        else if (arg.starts_with("--viewpoint="))
        {
            const std::string_view value = arg.substr(12);
            g7::u32 index = 0;
            const auto [end, error] = std::from_chars(value.data(), value.data() + value.size(), index);
            if (error != std::errc{} || end != value.data() + value.size())
            {
                G7_LOG_FATAL("game", "invalid value for --viewpoint: '{}'", value);
                return std::nullopt;
            }
            cli.viewpoint = index;
        }
        else if (arg == "--ui-sample")
        {
            cli.uiSample = true;
        }
        else if (arg == "--no-menu")
        {
            cli.noMenu = true;
        }
        else if (arg.starts_with("--perf="))
        {
            cli.perf = std::string(arg.substr(7));
        }
        else if (arg.starts_with("--perf-size="))
        {
            const std::string_view value = arg.substr(12);
            const g7::usize x = value.find('x');
            g7::u32 width = 0;
            g7::u32 height = 0;
            const bool ok = x != std::string_view::npos &&
                            std::from_chars(value.data(), value.data() + x, width).ptr == value.data() + x &&
                            std::from_chars(value.data() + x + 1, value.data() + value.size(), height).ptr ==
                                value.data() + value.size() &&
                            width >= 320 && height >= 200;
            if (!ok)
            {
                G7_LOG_FATAL("game", "invalid value for --perf-size: '{}' (WIDTHxHEIGHT, e.g. 1920x1080)",
                             value);
                return std::nullopt;
            }
            cli.perfWidth = width;
            cli.perfHeight = height;
        }
        else if (arg.starts_with("--perf-out="))
        {
            cli.perfOut = std::string(arg.substr(11));
        }
        else if (arg == "--benchmark")
        {
            cli.benchmark = true;
        }
        else if (arg.starts_with("--lod="))
        {
            const std::string_view value = arg.substr(6);
            if (value == "auto")
            {
                cli.lod = -1;
            }
            else if (value == "0" || value == "1" || value == "2")
            {
                cli.lod = value[0] - '0';
            }
            else
            {
                G7_LOG_FATAL("game", "invalid value for --lod: '{}' (auto, 0, 1 or 2)", value);
                return std::nullopt;
            }
        }
        else if (arg.starts_with("--walk="))
        {
            cli.walk = std::string(arg.substr(7));
        }
        else if (arg.starts_with("--walk-out="))
        {
            cli.walkOut = std::string(arg.substr(11));
        }
        else if (arg.starts_with("--script-api="))
        {
            cli.scriptApi = std::string(arg.substr(13));
        }
        else if (arg == "--editor")
        {
            cli.editor = true;
        }
        else if (arg.starts_with("--view-mesh="))
        {
            cli.viewMesh = std::string(arg.substr(12));
        }
        else if (arg == "--fullscreen")
        {
            cli.fullscreen = true;
        }
        else if (arg.starts_with("--max-fps="))
        {
            const std::string_view value = arg.substr(10);
            g7::u64 fps = 0;
            const auto [end, error] = std::from_chars(value.data(), value.data() + value.size(), fps);
            if (error != std::errc{} || end != value.data() + value.size())
            {
                G7_LOG_FATAL("game", "invalid value for --max-fps: '{}'", value);
                return std::nullopt;
            }
            cli.maxFps = fps;
        }
        else if (arg == "--no-user-config")
        {
            cli.noUserConfig = true;
        }
        else if (arg == "--fixed-step")
        {
            cli.fixedStep = true;
        }
        else if (arg == "--set" || arg.starts_with("--set="))
        {
            std::string_view setting = arg.substr(arg == "--set" ? 5 : 6);
            if (arg == "--set")
            {
                if (i + 1 >= argc)
                {
                    G7_LOG_FATAL("game", "--set needs key=value");
                    return std::nullopt;
                }
                setting = argv[++i];
            }
            auto parsed = parseSetting(setting);
            if (!parsed)
            {
                G7_LOG_FATAL("game", "{}", parsed.error().message);
                return std::nullopt;
            }
            cli.overrides.merge(parsed.value());
            G7_LOG_INFO("game", "--set {}", setting);
        }
        else if (arg.starts_with("--frames="))
        {
            const std::string_view value = arg.substr(9);
            g7::u64 frames = 0;
            const auto [end, error] = std::from_chars(value.data(), value.data() + value.size(), frames);
            if (error != std::errc{} || end != value.data() + value.size())
            {
                G7_LOG_FATAL("game", "invalid value for --frames: '{}'", value);
                return std::nullopt;
            }
            cli.frames = frames;
        }
        else if (auto view = g7::parseStartViewArgument(arg, cli.view); !view)
        {
            G7_LOG_FATAL("game", "{}", view.error().message);
            return std::nullopt;
        }
        else if (!view.value())
        {
            // Never start the engine on a typo: a window would open with settings nobody asked for.
            G7_LOG_FATAL("game", "unknown argument '{}' (see --help)", arg);
            std::fputs(kUsage, stderr);
            return std::nullopt;
        }
    }
    return cli;
}

void setupDirectories(const char* argv0, const std::string& userDirOverride)
{
    std::error_code ec;
    g7::fs::Path gameDir = std::filesystem::weakly_canonical(g7::fs::Path(argv0), ec).parent_path();
    if (ec || gameDir.empty())
    {
        gameDir = std::filesystem::current_path(ec);
    }
    g7::fs::Path userDir = gameDir / "userdata";
    if (!userDirOverride.empty())
    {
        userDir =
            g7::fs::fromUtf8(userDirOverride); // --user-dir: tests and the package test, never the real one
    }
    else if (auto prefPath = g7::platform::userDataDirectory("Gothar", "Gothar"))
    {
        userDir = std::move(prefPath).value();
    }
    else
    {
        G7_LOG_WARN("game", "{} - falling back to {}", prefPath.error().message, g7::fs::toUtf8(userDir));
    }
    g7::fs::setBaseDirectories({.gameDir = gameDir, .userDir = userDir});
    G7_LOG_DEBUG("game", "game directory: {}", g7::fs::toUtf8(gameDir));
    G7_LOG_DEBUG("game", "user directory: {}", g7::fs::toUtf8(userDir));
}

/// Default config shipped with the game, overridden key by key by the user config (unless `noUserConfig`) and
/// then by --set.
g7::Config loadSettings(g7::Config& shipped, bool noUserConfig, const g7::Config& overrides)
{
    g7::Config settings;
    if (auto defaults = g7::Config::load(g7::fs::gamePath("config/engine.toml")))
    {
        settings = std::move(defaults).value();
        shipped = settings;
    }
    else
    {
        G7_LOG_WARN("game", "default config not loaded ({}), using built-in defaults",
                    defaults.error().message);
    }

    const g7::fs::Path userConfig = g7::fs::userPath("config.toml");
    if (!noUserConfig && g7::fs::exists(userConfig))
    {
        if (auto user = g7::Config::load(userConfig))
        {
            settings.merge(user.value());
            G7_LOG_INFO("game", "user config applied: {}", g7::fs::toUtf8(userConfig));
        }
        else
        {
            G7_LOG_WARN("game", "user config ignored: {}", user.error().message);
        }
    }
    settings.merge(overrides);
    return settings;
}

g7::u32 toDimension(g7::i64 value, g7::u32 fallback)
{
    return value > 0 && value <= std::numeric_limits<int>::max() ? static_cast<g7::u32>(value) : fallback;
}
} // namespace

int main(int argc, char** argv)
{
    const auto cli = parseCommandLine(argc, argv);
    if (!cli)
    {
        return EXIT_FAILURE;
    }
    if (cli->version)
    {
        std::puts(g7::buildLine().c_str()); // "Gothar 0.3.0 (abc1234, release)"
        return EXIT_SUCCESS;
    }
    if (cli->help)
    {
        std::fputs(kUsage, stdout);
        return EXIT_SUCCESS;
    }
    setupDirectories(argv[0], cli->userDir);
    // Local crash reports (release.md part B, decisions 2 and 3): minidump and text, nothing is sent.
    const g7::fs::Path crashDir =
        cli->crashDir.empty() ? g7::fs::userPath("crashes") : g7::fs::fromUtf8(cli->crashDir);
    if (auto handler = g7::platform::installCrashHandler({crashDir, g7::buildLine(), true}); !handler)
    {
        G7_LOG_WARN("game", "no crash reports: {}", handler.error().message);
    }

    g7::EngineConfig config;
    config.crashDirectory = crashDir; // the main menu points out new reports once
    config.appName = "Gothar";
    config.settings = loadSettings(config.defaultSettings, cli->noUserConfig, cli->overrides);
    if (!cli->noUserConfig)
    {
        config.userConfig = g7::fs::userPath("config.toml"); // the options write here (M14 part F)
    }

    // Development builds name their build in the title (release.md part A); the release shows only the name.
#ifdef NDEBUG
    config.window.title = "Gothar";
#else
    config.window.title = g7::buildLine();
#endif
    config.window.size.width = toDimension(config.settings.get<g7::i64>("window.width", 1600), 1600);
    config.window.size.height = toDimension(config.settings.get<g7::i64>("window.height", 900), 900);
    if (config.settings.get<bool>("window.fullscreen", false))
    {
        config.window.mode = g7::platform::WindowMode::Fullscreen;
    }
    config.window.vsync = config.settings.get<bool>("window.vsync", true);
    if (const auto shaderDir = config.settings.find<std::string>("render.shader_dir"))
    {
        config.shaderDirectory = g7::fs::fromUtf8(*shaderDir);
    }
    config.maxFps =
        static_cast<g7::f64>(std::max<g7::i64>(0, config.settings.get<g7::i64>("window.max_fps", 240)));

    // Command line wins over config files.
    if (cli->fullscreen)
    {
        config.window.mode = g7::platform::WindowMode::Fullscreen;
    }
    if (!cli->viewMesh.empty())
    {
        config.viewMesh = g7::fs::fromUtf8(cli->viewMesh);
    }
    if (!cli->world.empty())
    {
        config.world = g7::fs::fromUtf8(cli->world);
    }
    config.start = cli->start;
    config.startTime = cli->time;
    config.weather = cli->weather;
    config.exec = cli->exec;
    config.view = cli->view;
    if (!cli->saveWorld.empty())
    {
        config.saveWorld = g7::fs::fromUtf8(cli->saveWorld);
    }
    if (!cli->scene.empty())
    {
        config.scene = g7::fs::fromUtf8(cli->scene);
    }
    if (!cli->screenshot.empty())
    {
        config.screenshot = g7::fs::fromUtf8(cli->screenshot);
    }
    if (cli->viewpoint)
    {
        config.viewpoint = *cli->viewpoint;
    }
    config.forcedLod = cli->lod;
    config.uiSample = cli->uiSample;
    if (cli->benchmark)
    {
        // Measure what the GPU can do: no VSync, no frame cap.
        config.benchmark = true;
        config.window.vsync = false;
        config.maxFps = 0.0;
    }
    if (cli->noGround)
    {
        config.ground = false;
    }
    config.player = !cli->editor; // the editor flies the camera itself
    if (cli->noSun)
    {
        config.sun = false;
    }
    if (cli->noRender)
    {
        config.render = false;
    }
    if (cli->maxFps)
    {
        config.maxFps = static_cast<g7::f64>(*cli->maxFps);
    }
    if (cli->frames)
    {
        config.maxFrames = *cli->frames;
    }
    if (cli->fixedStep)
    {
        config.fixedFrameSeconds = 1.0 / 60.0;
        config.randomSeed = config.randomSeed.value_or(1);
    }
    if (cli->smokeTest)
    {
        // Headless run used by CI: a few frames, then exit.
        config.headless = true;
        config.maxFrames = 10;
        config.fixedFrameSeconds = 1.0 / 60.0; // deterministic: 10 frames = 10 ticks
    }

    // Perf scenarios (docs/modules/perf.md part B): Leonberg unless --world says otherwise, 1600x900, as fast
    // as the machine allows, the same random numbers every run.
    if (!cli->perf.empty())
    {
        if (config.world.empty())
        {
            config.world = g7::fs::fromUtf8(kPerfWorld);
        }
        config.window.size = {cli->perfWidth, cli->perfHeight};
        // --fullscreen: borderless at desktop resolution (a 1920x1080 window does not fit a 1080p screen).
        config.window.mode =
            cli->fullscreen ? g7::platform::WindowMode::Fullscreen : g7::platform::WindowMode::Windowed;
        config.window.vsync = false;
        config.maxFps = 0.0;
        config.randomSeed = 1;
        config.settings.set<bool>("game.autosave", false); // level changes of the run (MD0) save nothing
    }

    // Without a world, scene or model the game starts in the main menu (M14 part F, F8).
    config.mainMenu = !config.headless && config.render && config.world.empty() && config.scene.empty() &&
                      config.viewMesh.empty() && !cli->editor && !config.benchmark && !cli->uiSample &&
                      !cli->noMenu && config.settings.get<bool>("menu.enabled", true);

    // Autopilot (docs/modules/tools.md): the route sets start point and time; the run is as fast as the
    // machine allows (fixed frame time, no frame cap, no VSync) and deterministic.
    std::optional<g7::walk::Route> route;
    if (!cli->walk.empty())
    {
        auto text = g7::fs::readFile(g7::fs::fromUtf8(cli->walk));
        auto parsed =
            text ? g7::walk::parseRoute(std::string_view(reinterpret_cast<const char*>(text.value().data()),
                                                         text.value().size()),
                                        cli->walk)
                 : g7::Result<g7::walk::Route>(text.error());
        if (!parsed)
        {
            G7_LOG_FATAL("game", "--walk: {}", parsed.error().message);
            return EXIT_FAILURE;
        }
        if (config.world.empty())
        {
            G7_LOG_FATAL("game", "--walk needs --world");
            return EXIT_FAILURE;
        }
        route = std::move(parsed).value();
        if (!route->start.empty())
        {
            config.start = route->start;
        }
        if (!route->time.empty())
        {
            config.startTime = route->time;
        }
        config.player = true;
        config.fixedFrameSeconds = 1.0 / 60.0;
        config.maxFps = 0.0;
        config.window.vsync = false;
    }

    g7::Engine engine(std::move(config));
    if (auto result = engine.init(); !result)
    {
        G7_LOG_FATAL("game", "engine init failed: {}", result.error().message);
        return EXIT_FAILURE;
    }
    if (!cli->scriptApi.empty())
    {
        // The reference of every engine function and event scripts can use (CI: game.script_api).
        const std::string markdown = engine.scriptApiMarkdown();
        if (auto written = g7::fs::writeFile(
                g7::fs::fromUtf8(cli->scriptApi),
                std::span(reinterpret_cast<const g7::u8*>(markdown.data()), markdown.size()));
            !written)
        {
            G7_LOG_FATAL("game", "--script-api: {}", written.error().message);
            return EXIT_FAILURE;
        }
        G7_LOG_INFO("game", "script API written to {}", cli->scriptApi);
        return EXIT_SUCCESS;
    }
    // Editor mode (docs/modules/tools.md): the same engine with the editor as a tool.
    std::optional<g7::editor::Editor> editor;
    if (cli->editor)
    {
        editor.emplace(engine);
        engine.addTool(*editor);
    }
    std::optional<g7::walk::Autopilot> autopilot;
    if (route)
    {
        autopilot.emplace(std::move(*route), g7::fs::fromUtf8(cli->walkOut.empty() ? "walk" : cli->walkOut));
        engine.addTool(*autopilot);
    }
    std::optional<g7::perf::PerfRun> perfRun;
    if (!cli->perf.empty())
    {
        perfRun.emplace(cli->perf, kPerfFile, g7::fs::fromUtf8(cli->perfOut.empty() ? "perf" : cli->perfOut),
                        cli->perfWidth, cli->perfHeight);
        engine.addTool(*perfRun);
    }
    const int exitCode = engine.run();
    return perfRun && !perfRun->succeeded() ? EXIT_FAILURE : exitCode;
}
