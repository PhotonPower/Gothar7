#include "PlayerFigure.hpp"

#include <g7/ai/Ai.hpp>
#include <g7/animation/Animation.hpp>
#include <g7/asset/Asset.hpp>
#include <g7/asset/ImageData.hpp>
#include <g7/asset/Procedural.hpp>
#include <g7/audio/Audio.hpp>
#include <g7/core/BuildInfo.hpp>
#include <g7/core/Clock.hpp>
#include <g7/core/Log.hpp>
#include <g7/core/Profiler.hpp>
#include <g7/core/StringUtil.hpp>
#include <g7/core/Version.hpp>
#include <g7/gameplay/Gameplay.hpp>
#include <g7/physics/Physics.hpp>
#include <g7/platform/Platform.hpp>
#include <g7/platform/Time.hpp>
#include <g7/render/Render.hpp>
#include <g7/runtime/AssetMounts.hpp>
#include <g7/runtime/Engine.hpp>
#include <g7/save/Save.hpp>
#include <g7/script/Script.hpp>
#include <g7/ui/Ui.hpp>
#include <g7/world/StartPoints.hpp>
#include <g7/world/World.hpp>
#include <g7/world/WorldScene.hpp>

#include <glm/gtc/matrix_transform.hpp>

#include <algorithm>
#include <array>
#include <charconv>
#include <cmath>
#include <filesystem>
#include <format>
#include <numeric>
#include <string_view>
#include <utility>

namespace g7
{
namespace
{
constexpr u64 kCreatureFocusBit = 1ull << 62; ///< as in EngineItems.cpp: the focus is a creature
/// Dusk colour until there is a sky (M4).
const Vec4 kClearColor{0.10f, 0.11f, 0.14f, 1.0f};
/// Hot reload of shaders and assets: on in development (debug) builds, off in release builds.
#ifdef NDEBUG
constexpr bool kHotReloadDefault = false;
#else
constexpr bool kHotReloadDefault = true;
#endif
/// Folders of files given on the command line (outside the mounts) overlay everything.
constexpr i32 kLocalMountPriority = 1000;
/// Evening sun of the interim environment (until the time of day, M4).
constexpr f32 kSunIntensity = 1.6f;

/// Shows which actions fire (--verbose); fulfils the M1 check "log output of the actions".
void logPressedActions(const platform::ActionMap& actions, const platform::Input& input)
{
    if (log::minLevel() > log::Level::Debug)
    {
        return;
    }
    for (usize i = 0; i < static_cast<usize>(platform::Action::Count); ++i)
    {
        const auto action = static_cast<platform::Action>(i);
        if (actions.pressed(input, action))
        {
            G7_LOG_DEBUG("engine", "action {}", platform::name(action));
        }
    }
}
} // namespace

Engine::Engine(EngineConfig config) : m_config(std::move(config))
{
}

Engine::~Engine()
{
    shutdown();
}

Result<void> Engine::init()
{
    m_startSeconds = platform::nowSeconds();
    G7_LOG_INFO("engine", "{} - starting '{}'", buildLine(), m_config.appName); // release.md part A

    if (m_config.simulationHz <= 0.0)
    {
        return Error{"simulationHz must be > 0"};
    }
    // Game time: [time] minute_seconds (real seconds per game minute), start "HH:MM" (or --time).
    m_gameTime.setSecondsPerMinute(m_config.settings.get<f64>("time.minute_seconds", 4.0));
    // AI LOD by count (M17 perf part D), also headless.
    m_simulationLimit =
        static_cast<u32>(std::max<i64>(0, m_config.settings.get<i64>("ai.max_simulated", 32)));
    // Job system (perf.md part C): [jobs] threads, 0 = automatic (cores - 1, at most 8), 1 = everything
    // serial.
    m_jobs = std::make_unique<JobSystem>(
        static_cast<u32>(std::clamp<i64>(m_config.settings.get<i64>("jobs.threads", 0), 0, 64)));
    G7_LOG_INFO("engine", "jobs: {} thread(s)", m_jobs->threads());
    const std::string startTime = m_config.startTime.empty()
                                      ? m_config.settings.get<std::string>("time.start", "08:00")
                                      : m_config.startTime;
    u32 hour = 24;
    u32 minute = 60;
    const char* const end = startTime.data() + startTime.size();
    const auto parsedHour = std::from_chars(startTime.data(), end, hour);
    if (parsedHour.ec == std::errc{} && parsedHour.ptr != end && *parsedHour.ptr == ':')
    {
        const auto parsedMinute = std::from_chars(parsedHour.ptr + 1, end, minute);
        minute = parsedMinute.ec == std::errc{} && parsedMinute.ptr == end ? minute : 60;
    }
    if (hour > 23 || minute > 59)
    {
        return Error{"invalid start time '" + startTime + "' (expected HH:MM)"};
    }
    m_gameTime.setTime(0, hour, minute);

    // Initialization order = dependency order (docs/02-architecture.md).
    // TODO(M1+): replace with real subsystem init calls as modules get implemented.
    const std::array<std::string_view, 12> modules = {
        platform::moduleName(), asset::moduleName(),     render::moduleName(), audio::moduleName(),
        physics::moduleName(),  animation::moduleName(), world::moduleName(),  script::moduleName(),
        ai::moduleName(),       gameplay::moduleName(),  ui::moduleName(),     save::moduleName()};
    for (const auto name : modules)
    {
        G7_LOG_DEBUG("engine", "module '{}' registered (stub)", name);
    }

    // Camera from [camera] (defaults: 70° vertical FOV, 0.1–1500 m, 0.1°/px mouse). Before the scene,
    // which places the camera.
    m_camera.fovY = toRadians(static_cast<f32>(m_config.settings.get<f64>("camera.fov", 70.0)));
    m_camera.nearPlane = static_cast<f32>(m_config.settings.get<f64>("camera.near", 0.1));
    m_camera.farPlane = static_cast<f32>(m_config.settings.get<f64>("camera.far", 2500.0));
    m_camera.transform.position = Vec3(0.0f, 1.8f, 6.0f);
    m_flyCamera.sensitivity =
        toRadians(static_cast<f32>(m_config.settings.get<f64>("camera.mouse_sensitivity", 0.1)));
    m_flyCamera.speed = static_cast<f32>(m_config.settings.get<f64>("camera.fly_speed", 10.0));
    m_flyCamera.attach(m_camera);

    const f64 assetsStart = platform::nowSeconds();
    if (auto assets = initAssets(); !assets)
    {
        return assets;
    }
    // Before any world: loading one builds its collision and puts the player on the start point.
    auto collision = physics::PhysicsWorld::create();
    if (!collision)
    {
        return Error{"cannot create the physics world: " + collision.error().message};
    }
    m_physics = std::move(collision).value();
    addLoadPhase("assets", assetsStart);

    initPlayer();
    initAudio(); // M13
    // Scripts before the world: their handlers hear world_loaded (M7).
    const f64 scriptsStart = platform::nowSeconds();
    mountScripts();
    if (auto scripts = initScripts(); !scripts)
    {
        G7_LOG_WARN("engine", "scripts: {}", scripts.error().message);
    }
    addLoadPhase("scripts", scriptsStart);

    if (m_config.headless || !m_config.render)
    {
        initEnvironment(); // the day cycle without a renderer too (daylight lights, tests)
    }
    if (!m_config.headless)
    {
        const f64 windowStart = platform::nowSeconds();
        platform::WindowDesc desc = m_config.window;
        desc.graphics = m_config.render ? platform::GraphicsApi::OpenGL : platform::GraphicsApi::None;
        auto window = platform::Window::create(desc);
        if (!window)
        {
            return Error{"cannot create window: " + window.error().message};
        }
        m_window = std::move(window).value();

        if (m_config.render)
        {
            auto context = platform::GlContext::create(*m_window);
            if (!context)
            {
                return Error{"cannot create OpenGL context: " + context.error().message};
            }
            m_glContext = std::move(context).value();
            auto device =
                render::Device::create(&platform::GlContext::procAddress, platform::GlContextDesc{}.debug);
            if (!device)
            {
                return Error{"cannot initialize renderer: " + device.error().message};
            }
            m_device = std::move(device).value();
            m_geometry = std::make_unique<render::GeometryArena>();
            m_glContext->setVSync(m_config.window.vsync);

            addLoadPhase("window, OpenGL", windowStart);
            const f64 shadersStart = platform::nowSeconds();
            if (auto result = initShaders(); !result)
            {
                return result;
            }
            addLoadPhase("shaders", shadersStart);
            if (m_config.mainMenu && m_config.world.empty() && m_config.scene.empty() &&
                m_config.viewMesh.empty())
            {
                // The main menu loads its world behind the loading screen (M14 part F).
                if (auto result = initSceneRendering(); !result)
                {
                    return result;
                }
            }
            else if (!m_config.world.empty() || !m_config.scene.empty() || !m_config.viewMesh.empty())
            {
                const f64 renderStart = platform::nowSeconds();
                auto result = initSceneRendering();
                addLoadPhase("scene rendering (targets, shadows, sky)", renderStart);
                if (result)
                {
                    result = !m_config.world.empty()   ? initWorld()
                             : !m_config.scene.empty() ? initScene()
                                                       : initViewMesh();
                }
                if (result && !m_config.saveWorld.empty())
                {
                    result = saveWorld(m_config.saveWorld);
                }
                if (!result)
                {
                    return result;
                }
            }
        }
        else
        {
            G7_LOG_INFO("engine", "rendering disabled (--no-render)");
        }
    }
    else
    {
        G7_LOG_INFO("engine", "headless mode (no window)");
    }
    // Without a renderer a world still loads: scene, collision and the player (the autopilot --walk
    // checks routes this way, docs/modules/tools.md).
    if (!m_device && !m_config.world.empty())
    {
        if (auto result = initWorld(); !result)
        {
            return result;
        }
        if (!m_config.saveWorld.empty())
        {
            if (auto saved = saveWorld(m_config.saveWorld); !saved)
            {
                return saved;
            }
        }
    }

    if (m_window)
    {
        const std::string scheme = m_config.settings.get<std::string>("input.scheme", "classic");
        m_actions = platform::ActionMap::fromConfig(m_config.settings, scheme);
        m_input.setStickDeadzone(static_cast<f32>(m_config.settings.get<f64>("input.stick_deadzone", 0.2)));
        G7_LOG_INFO("engine", "control scheme '{}'", scheme);
        initGameUi(); // M14: also without a renderer (layout and input in tests)
    }

    m_fixedStep = FixedStep(1.0 / m_config.simulationHz);
    m_framePacer = FramePacer(m_config.maxFps);
    m_frameTimer.reset();
    if (m_window && m_config.maxFps > 0.0)
    {
        G7_LOG_INFO("engine", "frame rate capped at {} fps", m_config.maxFps);
    }

    applyStartView(); // --cam, --yaw, --pitch, --fly, --player
    for (const std::string& line : m_config.exec)
    {
        if (auto r = runConsoleLine(line); !r)
        {
            G7_LOG_WARN("engine", "--exec {}: {}", line, r.error().message);
        }
    }
    if (m_config.mainMenu && m_window && m_config.world.empty() && m_config.scene.empty() &&
        m_config.viewMesh.empty())
    {
        startMainMenu();
    }
    m_initialized = true;
    return {};
}

int Engine::run()
{
    if (!m_initialized)
    {
        G7_LOG_ERROR("engine", "run() called before successful init()");
        return 1;
    }
    while (runFrame())
    {
    }
    G7_LOG_INFO("engine", "main loop finished after {} frames / {} ticks", m_frameCount, m_simTicks);
    return 0;
}

bool Engine::runFrame()
{
    if (!m_initialized || m_quitRequested)
    {
        return false;
    }
    G7_PROFILE_FRAME();
    G7_PROFILE_SCOPE("Engine::frame");
    if (m_window)
    {
        m_framePacer.frameStarted(platform::nowSeconds());
    }
    const f64 realSeconds =
        m_config.fixedFrameSeconds > 0.0 ? m_config.fixedFrameSeconds : m_frameTimer.elapsedSeconds();
    m_frameTimer.reset();
    m_frameSeconds = realSeconds;
    m_realTime += realSeconds;
    m_smoothedFrameSeconds =
        m_smoothedFrameSeconds > 0.0 ? m_smoothedFrameSeconds * 0.95 + realSeconds * 0.05 : realSeconds;

    m_input.beginFrame();
    if (m_window)
    {
        if (!m_window->pollEvents(m_input))
        {
            G7_LOG_INFO("engine", "quit requested by window");
            requestQuit();
        }
        else if (m_window->resizedSinceLastPoll())
        {
            const auto size = m_window->pixelSize();
            G7_LOG_DEBUG("engine", "window resized to {}x{} px", size.width, size.height);
        }
        logPressedActions(m_actions, m_input);
        if (m_actions.pressed(m_input, platform::Action::DebugUi))
        {
            setDebugUiVisible(!m_debugUiVisible);
        }
        if (m_actions.pressed(m_input, platform::Action::Console))
        {
            setConsoleOpen(!m_consoleOpen);
        }
        updateScripts(realSeconds);
        // The debug UI sees the input first: what it uses (hovered window, focused text field) the
        // game ignores.
        runDebugUi(realSeconds);
        const bool debugMouse = m_debugUiFrame && m_debugUi.wantsMouse();
        const bool debugKeyboard = m_debugUiFrame && m_debugUi.wantsKeyboard();
        // Then the game UI (M14): a blocking screen open at the start of the frame takes the game controls
        // away, so the key that closes it does not also act in the game.
        const bool gameUiBlocks = m_screens.blocksGameInput();
        updateGameUi(realSeconds, !debugMouse, !debugKeyboard);
        updateMenu(realSeconds); // menu choices, the loading screen (M14 part F)
        if (!debugKeyboard)
        {
            saveKeys(); // F5/F9 (M15 part D), also over a screen: a dialogue says why not
        }
        const bool uiMouse = debugMouse || gameUiBlocks;
        const bool uiKeyboard = debugKeyboard || gameUiBlocks;
        if (m_config.benchmark)
        {
            updateBenchmark(realSeconds); // drives the camera itself
        }
        else
        {
            if (!uiKeyboard && m_actions.pressed(m_input, platform::Action::DebugFly))
            {
                setFlyMode(!m_flyMode);
            }
            if (!uiKeyboard && m_actions.pressed(m_input, platform::Action::CopyPosition))
            {
                copyViewToClipboard();
            }
            updatePlayerInput(!uiMouse && !m_dialog, !uiKeyboard && !m_dialog); // talking: standing still
            if (m_menuMode && !m_flyMode)
            {
                updateMenuFlight(realSeconds); // behind the main menu (F8)
            }
            else if (!playerCameraActive())
            {
                updateDebugCamera(realSeconds, !uiMouse, !uiKeyboard);
            }
        }
        for (EngineTool* tool : m_tools)
        {
            tool->update(*this, realSeconds, uiMouse, uiKeyboard);
        }

        if (!uiKeyboard)
        {
            // The pause menu (M14 part F, F8); without the game UI the pause action toggles the pause.
            if (m_actions.pressed(m_input, platform::Action::Pause))
            {
                if (m_gameUi)
                {
                    openPauseMenu();
                }
                else
                {
                    setPaused(!m_paused);
                }
            }
            if (m_actions.pressed(m_input, platform::Action::DebugDraw))
            {
                setDebugOverlay(!m_debugOverlay);
            }
            if (m_actions.pressed(m_input, platform::Action::Inventory) && m_player.valid())
            {
                setInventoryOpen(!m_inventoryOpen);
            }
            if (m_actions.pressed(m_input, platform::Action::Log) && m_player.valid())
            {
                m_diaryOpen = !m_diaryOpen; // the diary (M10)
            }
            if (m_actions.pressed(m_input, platform::Action::Status) && m_player.valid())
            {
                m_statusOpen = !m_statusOpen; // the character sheet (M14 part E)
            }
            if (m_actions.pressed(m_input, platform::Action::Map) && m_player.valid() && m_gameUi)
            {
                openMapOfHero(); // only with a map item (F9)
            }
            // The action key (classic: Ctrl, modern: E) acts on the focus: items are picked up, mobs used
            // (M8).
            const bool actionKey = m_actions.pressed(m_input, platform::Action::Action) ||
                                   m_actions.pressed(m_input, platform::Action::Use);
            if (m_dialog)
            {
                dialogInput(); // M10: lines skipped, the menu chosen
            }
            else if (m_mobUse)
            {
                mobInput();
            }
            else if (actionKey && !m_inventoryOpen && m_player.valid() && !m_flyMode && m_focus &&
                     m_weaponMode == 0) // with the weapon drawn the action key fights (M11, K1)
            {
                if (m_focus->kind == gameplay::FocusKind::Item)
                {
                    (void)pickUpFocus();
                }
                else if (m_focus->kind == gameplay::FocusKind::Mob)
                {
                    (void)useFocusedMob();
                }
                else if (m_focus->kind == gameplay::FocusKind::Npc &&
                         focusedNpcLying()) // M11: the knocked out and the dead are looted
                {
                    (void)lootFocus();
                }
                else if (m_focus->kind == gameplay::FocusKind::Npc && m_playerInput.sneak)
                {
                    (void)pickpocketFocus(); // Gothic 1: sneaking up on someone (M8 part D)
                }
                else if (m_focus->kind == gameplay::FocusKind::Npc && heroStanding())
                {
                    (void)startDialog(static_cast<u32>(m_focus->id & ~kCreatureFocusBit)); // M10
                }
            }
        }
    }
    else
    {
        updateMenu(realSeconds); // a save game loads also without a window (M15, tests)
    }

    // While paused the accumulator is not fed, so nothing is caught up afterwards.
    const u32 steps = m_paused || m_screens.pausesGame() ? 0 : m_fixedStep.advance(realSeconds * m_timeScale);
    if (m_fixedStep.droppedSeconds() > 0.0)
    {
        // E.g. window dragged on Windows (modal loop), debugger break, loading stall.
        G7_LOG_DEBUG("engine", "frame hitch: {:.0f} ms, {:.0f} ms simulation time dropped",
                     realSeconds * 1000.0, m_fixedStep.droppedSeconds() * 1000.0);
    }
    if (steps > 0)
    {
        syncPhysics();
    }
    for (u32 i = 0; i < steps; ++i)
    {
        G7_PROFILE_SCOPE("Engine::fixedUpdate");
        // TODO(M7+): ai/gameplay fixed update
        fixedUpdatePlayer(static_cast<f32>(m_fixedStep.step()));
        fixedUpdateInteraction(static_cast<f32>(m_fixedStep.step()));
        fixedUpdateItemUse(static_cast<f32>(m_fixedStep.step()));
        fixedUpdateMobs(static_cast<f32>(m_fixedStep.step()));
        fixedUpdateMovers(static_cast<f32>(m_fixedStep.step()));    // dungeon D2
        fixedUpdatePlates();                                        // dungeon D3
        fixedUpdateTeleports(static_cast<f32>(m_fixedStep.step())); // dungeon D4
        fixedUpdateCreatures(static_cast<f32>(m_fixedStep.step()));
        m_particles.update(static_cast<f32>(m_fixedStep.step())); // effects (M12)
        fixedUpdateCombat(static_cast<f32>(m_fixedStep.step()));
        fixedUpdateSpawns(); // E8: a boss dead opens the arena
        fixedUpdateProjectiles(static_cast<f32>(m_fixedStep.step()));
        fixedUpdateBurning(static_cast<f32>(m_fixedStep.step())); // M12, decision B
        fixedUpdateGlow(static_cast<f32>(m_fixedStep.step()));    // M17 part G
        fixedUpdateLight(static_cast<f32>(m_fixedStep.step()));   // the light spell's orb
        fixedUpdateDialog(static_cast<f32>(m_fixedStep.step()));
        if (m_scripts)
        {
            G7_PROFILE_SCOPE("scripts");
            m_scripts->tick(m_fixedStep.step()); // after/every run in simulation time
        }
        {
            G7_PROFILE_SCOPE("physics");
            m_physics.step(m_fixedStep.step());
        }
        const world::TriggerProbe probe{kCameraProbe, triggerProbePosition(), true};
        m_triggers.update(m_scene, std::span(&probe, 1));
        performHeroTeleport();                                 // dungeon D4: after the trigger update
        m_events.update(static_cast<f32>(m_fixedStep.step())); // dungeon D1: what the triggers sent
        m_gameTime.advance(m_fixedStep.step());                // global: keeps running across level changes
        updateWeather();
        ++m_simTicks;
        if (m_pendingWorldChange)
        {
            break; // the level change happens before the next step: the old world is done
        }
    }
    if (m_pendingWorldChange)
    {
        performWorldChange(); // between simulation and rendering, never inside either
    }
    updateFocus(); // after the simulation: what the hero looks at now
    // Finished asset loads become visible here, once per frame on the main thread; hot reload
    // looks for changed files first and re-uploads affected models afterwards.
    m_assets->checkForChanges(platform::nowSeconds());
    m_assets->update();
    refreshMovementSettings();
    updatePlayerCamera(realSeconds); // after the steps: the drawn feet are interpolated between them
    updateAudio(realSeconds);        // the listener at the camera (M13)
    if (m_device)
    {
        refreshReloadedModels();
    }

    {
        G7_PROFILE_SCOPE("Engine::render");
        if (m_device)
        {
            // TODO(M2): scene rendering with frameAlpha(); for now the frame is only cleared.
            const auto size = m_window->pixelSize();
            m_shaders->update(platform::nowSeconds());
            renderScene(size.width, size.height);
            const bool lastFrame =
                m_quitRequested || (m_config.maxFrames != 0 && m_frameCount + 1 >= m_config.maxFrames);
            if (lastFrame && !m_config.screenshot.empty())
            {
                saveScreenshot(size.width, size.height, m_config.screenshot);
            }
            if (m_screenshotRequest)
            {
                saveScreenshot(size.width, size.height, *m_screenshotRequest);
                m_screenshotRequest.reset();
            }
            m_glContext->swapBuffers();
        }
        // Real time, so timed debug items also expire while the game is paused.
        m_debugDraw.advance(static_cast<f32>(m_frameSeconds));
    }

    finishPendingSave(); // after the frame that took its thumbnail
    updatePlayTime(m_frameSeconds);
    ++m_frameCount;
    if (m_frameCount == 1)
    {
        addLoadPhase("first frame", m_startSeconds);
    }
    if (!m_modelsSettled && m_assets && m_assets->pendingCount() == 0)
    {
        m_modelsSettled = true; // streamed models (houses, figures) are all on the GPU now
        addLoadPhase("models settled", m_startSeconds);
    }
    if (m_config.maxFrames != 0 && m_frameCount >= m_config.maxFrames)
    {
        requestQuit();
    }

    if (m_window && !m_quitRequested)
    {
        G7_PROFILE_SCOPE("Engine::frameCap");
        platform::sleepPrecise(m_framePacer.secondsUntilNextFrame(platform::nowSeconds()));
    }
    return !m_quitRequested;
}

Result<void> Engine::initShaders()
{
    const fs::Path root =
        m_config.shaderDirectory.empty() ? fs::gamePath("shaders") : m_config.shaderDirectory;
    m_shaders = std::make_unique<render::ShaderLibrary>(*m_device, root);
    m_shaders->setHotReload(m_config.settings.get<bool>("render.shader_hot_reload", kHotReloadDefault));
    G7_LOG_INFO("engine", "shaders from {}{}", fs::toUtf8(root),
                m_shaders->hotReload() ? " (hot-reload)" : "");

    auto background = m_shaders->load("background", {"background.vert", "background.frag", {}});
    if (!background)
    {
        return Error{"cannot load shaders: " + background.error().message};
    }
    render::rhi::PipelineDesc desc;
    m_backgroundProgram = background.value();
    desc.program = m_backgroundProgram;
    desc.cull = render::rhi::CullMode::None;
    desc.depthTest = false;
    desc.depthWrite = false;
    auto pipeline = m_device->createPipeline(desc);
    if (!pipeline)
    {
        return Error{"cannot create background pipeline: " + pipeline.error().message};
    }
    m_backgroundPipeline = std::move(pipeline).value();

    auto post = render::PostProcess::create(*m_device, *m_shaders);
    if (!post)
    {
        return Error{"cannot create post pass: " + post.error().message};
    }
    m_post = std::move(post).value();
    if (auto bloom = render::Bloom::create(*m_device, *m_shaders); bloom)
    {
        m_bloom = std::move(bloom).value();
    }
    else
    {
        G7_LOG_WARN("engine", "bloom: {} (no bloom)", bloom.error().message);
    }
    m_bloomSettings.enabled = m_config.settings.get<bool>("render.bloom", true);
    if (auto water = render::WaterRenderer::create(*m_device, *m_shaders); water)
    {
        m_waterRenderer = std::move(water).value();
    }
    else
    {
        G7_LOG_WARN("engine", "water: {} (no water surfaces)", water.error().message);
    }
    applySetting("render.water_quality");
    if (auto ssao = render::Ssao::create(*m_device, *m_shaders); ssao)
    {
        m_ssao = std::move(ssao).value();
    }
    else
    {
        G7_LOG_WARN("engine", "ssao: {} (no ambient occlusion)", ssao.error().message);
    }
    applySetting("render.ssao");
    if (auto rain = render::RainRenderer::create(*m_device, *m_shaders); rain)
    {
        m_rain = std::move(rain).value();
    }
    else
    {
        G7_LOG_WARN("engine", "rain: {} (no rain)", rain.error().message);
    }
    applySetting("render.weather");
    applySetting("render.rain_quality");
    applySetting("render.window_reflections");
    applySetting("render.wind");
    applySetting("render.spell_distortion");
    auto debugRenderer = render::DebugDrawRenderer::create(*m_device, *m_shaders);
    if (!debugRenderer)
    {
        return Error{"cannot create debug draw: " + debugRenderer.error().message};
    }
    m_debugRenderer = std::move(debugRenderer).value();
    if (auto particles = render::ParticleRenderer::create(*m_device, *m_shaders); particles)
    {
        m_particleRenderer = std::move(particles).value();
    }
    else
    {
        G7_LOG_WARN("engine", "particles: {} (no effects drawn)", particles.error().message);
    }
    m_debugOverlay = m_config.settings.get<bool>("render.debug_draw", false);
    m_simulationDistance = static_cast<f32>(m_config.settings.get<f64>("ai.simulation_distance", 80.0));

    auto debugUi = ui::DebugUi::create(m_device.get(), m_shaders.get(), m_window->displayScale());
    if (!debugUi)
    {
        return Error{"cannot create debug UI: " + debugUi.error().message};
    }
    m_debugUi = std::move(debugUi).value();
    m_debugUiVisible = m_config.settings.get<bool>("render.debug_ui", false);
    const auto size = m_window->pixelSize();
    auto target = render::SceneTarget::create(*m_device, size.width, size.height);
    if (!target)
    {
        return Error{"cannot create scene target: " + target.error().message};
    }
    m_sceneTarget = std::move(target).value();
    m_postSettings.tonemapper = render::tonemapperFromName(
        m_config.settings.get<std::string>("render.tonemap", "aces"), render::Tonemapper::Aces);
    m_postSettings.exposure = static_cast<f32>(m_config.settings.get<f64>("render.exposure", 1.0));
    initEnvironment();
    return {};
}

Result<void> Engine::initSceneRendering()
{
    // Sun shadows (render.md): [render] shadow_* with the defaults 4 x 2048², 150 m.
    render::ShadowSettings shadows;
    m_shadowCadence = m_config.settings.get<bool>("render.shadow_far_cadence", true);
    shadows.cascades =
        static_cast<u32>(std::clamp<i64>(m_config.settings.get<i64>("render.shadow_cascades", 4), 1, 4));
    shadows.resolution = static_cast<u32>(
        std::clamp<i64>(m_config.settings.get<i64>("render.shadow_resolution", 2048), 256, 8192));
    shadows.distance = static_cast<f32>(m_config.settings.get<f64>("render.shadow_distance", 150.0));
    m_shadowDebug = m_config.settings.get<bool>("render.shadow_debug", false);
    m_cullSettings.viewDistance = static_cast<f32>(m_config.settings.get<f64>("render.view_distance", 400.0));
    m_cullSettings.sizeCull = static_cast<f32>(m_config.settings.get<f64>("render.size_cull", 0.005));
    m_cullSettings.farDistance =
        static_cast<f32>(m_config.settings.get<f64>("render.far_view_distance", 1500.0));
    m_cullSettings.farRadius = static_cast<f32>(m_config.settings.get<f64>("render.far_view_radius", 4.0));
    // Indoors: nothing beyond this (m) is drawn or casts a shadow (render.md "Innenräume"); 0 = off.
    m_indoorViewDistance = static_cast<f32>(m_config.settings.get<f64>("render.indoor_view_distance", 30.0));
    m_indoorShadowDistance =
        static_cast<f32>(m_config.settings.get<f64>("render.indoor_shadow_distance", 12.0));
    // Outside: the furniture of rooms farther than this (m) is not drawn and casts no shadow; 0 = off.
    m_indoorCullDistance = static_cast<f32>(m_config.settings.get<f64>("render.indoor_cull_distance", 12.0));
    m_lodSettings.lod1Distance = static_cast<f32>(m_config.settings.get<f64>("render.lod1_distance", 60.0));
    m_lodSettings.lod2Distance = static_cast<f32>(m_config.settings.get<f64>("render.lod2_distance", 150.0));
    m_lodSettings.hysteresis = static_cast<f32>(m_config.settings.get<f64>("render.lod_hysteresis", 0.1));
    // Props and other small things (bounding radius below lod_small_radius) switch sooner (render.md "LOD").
    m_lodSettings.smallRadius = static_cast<f32>(m_config.settings.get<f64>("render.lod_small_radius", 1.5));
    m_lodSettings.smallScale = static_cast<f32>(m_config.settings.get<f64>("render.lod_small_scale", 0.35));
    // Lights per frame (render.md "Lichter je Bild"): effects first, then the nearest visible up to
    // max_lights.
    m_lightBudget.maxLights = static_cast<u32>(std::clamp<i64>(
        m_config.settings.get<i64>("render.max_lights", 128), 1, render::LightList::kMaxPerFrame));
    m_lightBudget.distance = static_cast<f32>(m_config.settings.get<f64>("render.light_distance", 120.0));
    m_lightBudget.windowRadius =
        static_cast<f32>(m_config.settings.get<f64>("render.window_light_radius", 25.0));
    m_figureCull.distance = static_cast<f32>(m_config.settings.get<f64>("render.figure_distance", 150.0));
    m_figureCull.shadowDistance =
        static_cast<f32>(m_config.settings.get<f64>("render.figure_shadow_distance", 40.0));
    m_lodSettings.forced = m_config.forcedLod;
    // multi_draw: "auto" (default) batches except on Intel GPUs - there the GPU is the limit and the
    // batches measured ~10 % slower (render.md); true/false or "on"/"off" force it.
    const auto forced = m_config.settings.find<bool>("render.multi_draw");
    const std::string multiMode =
        forced ? (*forced ? "on" : "off") : m_config.settings.get<std::string>("render.multi_draw", "auto");
    const bool intel = toLower(m_device->info().vendor).find("intel") != std::string::npos;
    m_multiDraw = multiMode == "on" || (multiMode == "auto" && !intel);
    G7_LOG_INFO("engine", "multi-draw batches {} ({})", m_multiDraw ? "on" : "off",
                multiMode != "auto" ? "forced"
                : intel             ? "auto: off on Intel GPUs"
                                    : "auto");
    auto shadowMap = render::ShadowMap::create(*m_device, shadows);
    if (!shadowMap)
    {
        return Error{"cannot create shadow map: " + shadowMap.error().message};
    }
    m_shadowMap = std::move(shadowMap).value();
    m_cascadesDrawn.clear(); // a new map holds nothing yet

    const auto anisotropy = static_cast<f32>(m_config.settings.get<f64>("render.anisotropy", 8.0));
    auto renderer = render::MeshRenderer::create(*m_device, *m_shaders, anisotropy, shadows);
    if (!renderer)
    {
        return Error{"cannot create mesh renderer: " + renderer.error().message};
    }
    m_meshRenderer = std::move(renderer).value();
    if (auto grass = render::GrassRenderer::create(*m_device, *m_shaders, shadows); grass)
    {
        m_grass = std::move(grass).value();
    }
    else
    {
        G7_LOG_WARN("engine", "grass: {} (no grass)", grass.error().message);
    }
    m_grassDirty = true; // a new buffer
    applyGrassSetting();
    return {};
}

Result<void> Engine::initAssets()
{
    // Mounts from [assets]; development builds also see the repository's assets/ folder.
#if defined(G7_DEV_ASSET_ROOT)
    const fs::Path devRoot = fs::fromUtf8(G7_DEV_ASSET_ROOT);
#else
    const fs::Path devRoot;
#endif
    auto mounts = assetMounts(m_config.settings, fs::baseDirectories().gameDir, devRoot);
    if (!mounts)
    {
        return Error{"invalid [assets] configuration: " + mounts.error().message};
    }
    for (const MountSpec& spec : mounts.value())
    {
        if (auto id = m_vfs.mount(spec.source, spec.priority, spec.mountPoint); !id)
        {
            // A missing data folder must not stop the engine (e.g. no cooked data yet).
            G7_LOG_WARN("engine", "asset mount skipped: {}", id.error().message);
        }
    }
    asset::AssetManagerDesc desc;
    desc.hotReload = m_config.settings.get<bool>("assets.hot_reload", kHotReloadDefault);
    m_assets = std::make_unique<asset::AssetManager>(m_vfs, desc);
    if (desc.hotReload)
    {
        G7_LOG_INFO("engine", "asset hot reload on");
    }
    return {};
}

Result<std::string> Engine::resolveAssetArgument(const fs::Path& argument)
{
    const std::string text = fs::toUtf8(argument);
    if (auto path = asset::normalizeVfsPath(text); path && m_vfs.exists(path.value()))
    {
        return path.value();
    }
    // A file on disk outside the mounts (e.g. a downloaded model): mount its folder under local/,
    // so files next to it (glTF buffers, textures, a scene's models) resolve too.
    std::error_code ec;
    if (!std::filesystem::is_regular_file(argument, ec))
    {
        return Error{"'" + text + "' is neither a file in the VFS nor on disk"};
    }
    const fs::Path folder = std::filesystem::absolute(argument, ec).parent_path();
    if (auto id = m_vfs.mount(folder, kLocalMountPriority, "local"); !id)
    {
        return id.error();
    }
    return "local/" + fs::toUtf8(argument.filename());
}

const LoadedModel* Engine::model(std::string_view path) const
{
    const auto found = m_models.find(path);
    return found != m_models.end() ? found->second.get() : nullptr;
}

void Engine::requestImages(LoadedModel& loaded, std::vector<std::string>* imagePaths)
{
    // External images from the VFS root (cooked meshes) or next to the mesh (glTF).
    const asset::MeshData& data = *loaded.source.get();
    loaded.images.assign(data.images.size(), {});
    for (usize i = 0; i < data.images.size(); ++i)
    {
        const asset::ImageSource& source = data.images[i];
        if (source.uri.empty())
        {
            continue; // embedded: MaterialSet decodes it
        }
        const auto candidates = imageCandidates(loaded.name, source.uri);
        const auto found = std::find_if(candidates.begin(), candidates.end(),
                                        [&](const std::string& c) { return m_vfs.exists(c); });
        if (found == candidates.end())
        {
            G7_LOG_WARN("engine", "{}: image '{}' not found in the VFS", loaded.name, source.uri);
            continue;
        }
        loaded.images[i] = m_assets->load<asset::TextureData>(*found);
        if (imagePaths != nullptr &&
            std::none_of(imagePaths->begin(), imagePaths->end(),
                         [&](const std::string& p) { return equalsIgnoreCase(p, *found); }))
        {
            imagePaths->push_back(*found);
        }
    }
}

Result<void> Engine::uploadModel(LoadedModel& loaded)
{
    // Built aside and swapped in only on success: a broken reload keeps the working model.
    const asset::MeshData& data = *loaded.source.get();
    auto mesh = render::Mesh::create(*m_device, *m_geometry, data);
    if (!mesh)
    {
        return Error{"cannot upload mesh " + loaded.name + ": " + mesh.error().message};
    }
    // Missing or broken textures are warnings (neutral fallbacks), not a reason to refuse the model.
    auto materials = render::MaterialSet::create(
        *m_device, data,
        [&](const asset::ImageSource& source) -> render::ExternalImage
        {
            const auto index = static_cast<usize>(&source - data.images.data());
            const asset::Handle<asset::TextureData>& image = loaded.images[index];
            if (image.failed() && image.valid())
            {
                G7_LOG_WARN("engine", "{}: {}", loaded.name, image.error());
            }
            // Shared by VFS path: models using the same image upload it once (TextureCache).
            return {image.get(), image.path(), image.version()};
        },
        m_meshRenderer.defaults(),
        m_meshRenderer.textureCache()); // shared neutral textures: models batch together
    if (!materials)
    {
        return Error{"cannot create materials for " + loaded.name + ": " + materials.error().message};
    }
    loaded.mesh = std::move(mesh).value();
    loaded.materials = std::move(materials).value();
    loaded.sourceVersion = loaded.source.version();
    loaded.imageVersions.resize(loaded.images.size());
    for (usize i = 0; i < loaded.images.size(); ++i)
    {
        loaded.imageVersions[i] = loaded.images[i].version();
    }
    G7_LOG_DEBUG("engine", "uploaded {} ({} vertices, {} submeshes, {} materials)", loaded.name,
                 data.vertices.size(), loaded.mesh.submeshes().size(), loaded.materials.size());
    return {};
}

Result<void> Engine::loadModels(const std::vector<std::string>& paths)
{
    // 1. Meshes on the asset workers, in parallel.
    const Stopwatch timer;
    std::vector<std::unique_ptr<LoadedModel>> pending;
    for (const std::string& path : paths)
    {
        const bool queued = std::any_of(pending.begin(), pending.end(),
                                        [&](const auto& m) { return equalsIgnoreCase(m->name, path); });
        if (!queued && model(path) == nullptr)
        {
            auto loaded = std::make_unique<LoadedModel>();
            loaded->name = path;
            // The scene names the model; a cooked .g7mesh of it is loaded instead when present.
            loaded->source = m_assets->load<asset::MeshData>(preferCooked(m_vfs, path));
            pending.push_back(std::move(loaded));
        }
    }
    m_assets->waitAll();

    // 2. Their images (repeated paths are shared by the cache).
    std::vector<std::string> imagePaths; // distinct, for the log
    for (const auto& loaded : pending)
    {
        if (loaded->source.failed())
        {
            return Error{"cannot load mesh: " + loaded->source.error()};
        }
        requestImages(*loaded, &imagePaths);
    }
    m_assets->waitAll();

    // 3. Upload on the main thread.
    for (auto& loaded : pending)
    {
        loaded->bounds = loaded->source.get()->bounds;
        if (m_device)
        {
            if (auto uploaded = uploadModel(*loaded); !uploaded)
            {
                return uploaded;
            }
        }
        std::string key = loaded->name;
        m_models.emplace(std::move(key), std::move(loaded));
    }
    if (!pending.empty())
    {
        // Image textures are shared by VFS path (TextureCache): one upload per distinct image and use.
        G7_LOG_INFO("engine", "loaded {} models and {} images in {:.0f} ms ({} image textures on the GPU)",
                    pending.size(), imagePaths.size(), timer.elapsedSeconds() * 1000.0,
                    m_device ? m_meshRenderer.textureCache()->size() : 0);
    }
    return {};
}

void Engine::refreshReloadedModels()
{
    // Hot reload: a model whose mesh or one of its images has a new version is uploaded again; all
    // its instances use it right away.
    for (auto& [path, loaded] : m_models)
    {
        const bool meshChanged =
            loaded->source.isReady() && loaded->source.version() != loaded->sourceVersion;
        bool imagesChanged = false;
        for (usize i = 0; i < loaded->images.size() && i < loaded->imageVersions.size(); ++i)
        {
            imagesChanged = imagesChanged || (loaded->images[i].isReady() &&
                                              loaded->images[i].version() != loaded->imageVersions[i]);
        }
        if (!meshChanged && !imagesChanged)
        {
            continue;
        }
        if (meshChanged)
        {
            // The new mesh may reference other images.
            requestImages(*loaded, nullptr);
            m_assets->waitAll();
        }
        if (auto uploaded = uploadModel(*loaded); !uploaded)
        {
            G7_LOG_WARN("engine", "hot reload of {} failed, keeping the previous version: {}", path,
                        uploaded.error().message);
            loaded->sourceVersion = loaded->source.version(); // do not retry every frame
            continue;
        }
        for (SceneInstance& instance : m_instances)
        {
            if (instance.model == loaded.get())
            {
                instance.bounds = loaded->bounds.transformed(instance.transform);
                m_cullGridDirty = true;
                m_rain.invalidateMap(); // M17 R: the occluders changed
                m_physicsDirty = true;
            }
        }
        G7_LOG_INFO("engine", "hot reload: {} updated", path);
    }
}

void Engine::addInstance(const LoadedModel& model, const Mat4& transform, bool sizeCullable, world::VobId vob)
{
    const AABB bounds = model.bounds.transformed(transform);
    // Scene bounds without the ground plate (debug grid, overlay).
    if (&model != m_groundModel.get())
    {
        m_sceneBounds =
            m_sceneBounds.max.x < m_sceneBounds.min.x
                ? bounds
                : AABB{glm::min(m_sceneBounds.min, bounds.min), glm::max(m_sceneBounds.max, bounds.max)};
    }
    m_instances.push_back({&model, transform, bounds, sizeCullable, vob});
    m_cullGridDirty = true;
    m_probesDirty = true;                // M17 windows F2: placed anew (after the collision)
    m_instanceRoomsGeneration = ~u64{0}; // find the rooms holding it (swinging doors and reloads keep them)
    m_rain.invalidateMap();              // M17 R: the occluders changed
    m_physicsDirty = true;
}

Result<void> Engine::addGround(f32 size, const Vec3& color, f32 height)
{
    // Ground plate (it receives the shadows), 1 m texture tiles.
    const asset::MeshData plane = asset::makePlane(size, 1.0f, Vec4(color, 1.0f));
    m_groundModel = std::make_unique<LoadedModel>();
    m_groundModel->bounds = plane.bounds;
    if (m_device) // without one (--no-render) the plate only collides
    {
        auto mesh = render::Mesh::create(*m_device, *m_geometry, plane);
        auto materials = render::MaterialSet::create(*m_device, plane, render::MaterialSet::ImageLookup{},
                                                     m_meshRenderer.defaults());
        if (!mesh || !materials)
        {
            return Error{"cannot create ground plate"};
        }
        m_groundModel->mesh = std::move(mesh).value();
        m_groundModel->materials = std::move(materials).value();
    }
    m_groundModel->name = "ground";
    addInstance(*m_groundModel, glm::translate(Mat4(1.0f), Vec3(0.0f, height, 0.0f)), false);
    return {};
}

void Engine::setViewpoint(const SceneViewpoint& viewpoint)
{
    m_camera.transform.position = viewpoint.position;
    m_camera.transform.rotation = quatFromEuler(viewpoint.pitch, viewpoint.yaw, 0.0f);
    m_flyCamera.attach(m_camera);
}

Result<void> Engine::initViewMesh()
{
    auto path = resolveAssetArgument(m_config.viewMesh);
    if (!path)
    {
        return Error{"cannot load mesh: " + path.error().message};
    }
    if (auto loadedModels = loadModels({path.value()}); !loadedModels)
    {
        return loadedModels;
    }
    const LoadedModel& loaded = *model(path.value());
    addInstance(loaded, Mat4(1.0f));
    m_sceneName = fs::toUtf8(fs::fromUtf8(loaded.name).filename());

    // Frame the model: look at its centre from the front-right, at 2.5x its radius.
    const AABB bounds = loaded.bounds;
    const f32 radius = std::max(glm::length(bounds.extents()), 0.5f);
    if (m_config.ground)
    {
        if (auto ground = addGround(std::max(radius * 8.0f, 20.0f), Vec3(0.45f, 0.42f, 0.36f), bounds.min.y);
            !ground)
        {
            return ground;
        }
    }

    // A warm "torch" above the front-right of the model shows the point lights.
    m_lights.clear();
    const Vec3 torchOffset = Vec3(0.6f, 0.8f, 0.6f) * radius;
    // The falloff is in metres (1 / (d² + 1)); scale the intensity so the torch lights any model size.
    const f32 torchIntensity = 2.0f * (glm::dot(torchOffset, torchOffset) + 1.0f);
    m_lights.push_back(
        {bounds.center() + torchOffset, radius * 2.5f, Vec3(1.0f, 0.62f, 0.3f), torchIntensity});
    m_camera.transform.position = bounds.center() + glm::normalize(Vec3(0.6f, 0.4f, 1.0f)) * radius * 2.5f;
    m_camera.transform.rotation = lookRotation(bounds.center() - m_camera.transform.position);
    m_flyCamera.speed = std::max(radius, 1.0f);
    m_flyCamera.attach(m_camera);
    G7_LOG_INFO("engine", "viewing {} ({} submeshes, {} materials, {:.1f} m across)", loaded.name,
                loaded.mesh.submeshes().size(), loaded.materials.size(), radius * 2.0f);
    return {};
}

Result<void> Engine::initScene()
{
    auto scenePath = resolveAssetArgument(m_config.scene);
    auto scene = scenePath ? loadSceneFile(m_vfs, scenePath.value()) : Result<SceneFile>(scenePath.error());
    if (!scene)
    {
        return Error{"cannot load scene: " + scene.error().message};
    }
    const SceneFile& file = scene.value();
    // The test scene becomes world vobs, so it renders (and saves, --save-world) like a .g7world.
    for (const SceneObject& object : file.objects)
    {
        auto vob = m_scene.spawnVob(
            {fs::toUtf8(fs::fromUtf8(object.mesh).stem()), Transform::fromMatrix(object.transform)});
        if (!vob)
        {
            return vob.error();
        }
        m_scene.set<world::MeshRef>(vob.value(), {object.mesh});
    }
    for (const SceneLight& light : file.lights)
    {
        Transform at;
        at.position = light.position;
        auto vob = m_scene.spawnVob({"LIGHT", at});
        if (!vob)
        {
            return vob.error();
        }
        m_scene.set<world::LightSource>(vob.value(), {light.color, light.radius, light.intensity, 0.0f});
    }
    if (auto instantiated = instantiateScene(); !instantiated)
    {
        return instantiated;
    }
    if (file.groundSize > 0.0f && m_config.ground)
    {
        if (auto ground = addGround(file.groundSize, file.groundColor, 0.0f); !ground)
        {
            return ground;
        }
    }

    // Overrides of the interim environment (set up by initEnvironment before).
    const SceneEnvironment& env = file.environment;
    m_environment.sunDirection = env.sunDirection.value_or(m_environment.sunDirection);
    m_environment.sunColor = env.sunColor.value_or(m_environment.sunColor);
    if (m_config.sun)
    {
        m_environment.sunIntensity = env.sunIntensity.value_or(m_environment.sunIntensity);
    }
    m_environment.ambientSky = env.ambientSky.value_or(m_environment.ambientSky);
    m_environment.ambientGround = env.ambientGround.value_or(m_environment.ambientGround);
    m_environment.fogColor = env.fogColor.value_or(m_environment.fogColor);
    m_environment.fogStart = env.fogStart.value_or(m_environment.fogStart);
    m_fogStart = m_environment.fogStart;
    m_environment.fogDensity = env.fogDensity.value_or(m_environment.fogDensity);

    m_viewpoints = file.viewpoints;
    if (!m_viewpoints.empty())
    {
        if (m_config.viewpoint >= m_viewpoints.size())
        {
            G7_LOG_WARN("engine", "scene has no viewpoint {}, using 0", m_config.viewpoint);
        }
        setViewpoint(m_viewpoints[m_config.viewpoint < m_viewpoints.size() ? m_config.viewpoint : 0]);
    }
    m_sceneName = fs::toUtf8(fs::fromUtf8(scenePath.value()).filename());
    G7_LOG_INFO("engine", "scene {}: {} objects ({} models), {} lights, {} viewpoints", scenePath.value(),
                m_instances.size(), m_models.size(), file.lights.size(), m_viewpoints.size());
    return {};
}

Result<void> Engine::instantiateScene()
{
    // Models of all mesh vobs in one batch, then one render instance per vob at its world matrix.
    m_scene.updateTransforms();
    std::vector<std::string> meshes;
    m_scene.each<world::MeshRef>([&](entt::entity, const world::MeshRef& mesh)
                                 { meshes.push_back(mesh.path); });
    if (auto loaded = loadModels(meshes); !loaded)
    {
        return loaded;
    }
    m_scene.each<world::Vob, world::MeshRef, world::WorldTransform>(
        [&](entt::entity, const world::Vob& vob, const world::MeshRef& mesh,
            const world::WorldTransform& world)
        {
            // Cached under the path of its first use; the VFS matches case-insensitively.
            const LoadedModel* loaded = model(mesh.path);
            if (loaded == nullptr)
            {
                const auto found = std::find_if(m_models.begin(), m_models.end(), [&](const auto& entry)
                                                { return equalsIgnoreCase(entry.first, mesh.path); });
                loaded = found->second.get();
            }
            addInstance(*loaded, world.matrix, mesh.category == world::VobCategory::Deco, vob.id);
        });
    // Water: the boxes for swimming, and their surfaces for the water pass (M17 W1).
    m_water.rebuild(m_scene);
    rebuildWaterSurfaces();
    rebuildWorldItems();
    rebuildMobs();
    rebuildMovers();    // dungeon D2
    rebuildPlates();    // dungeon D3
    rebuildTeleports(); // dungeon D4
    rebuildEventNet();  // dungeon D1: after the mobs (doors are targets)
    m_lights.clear();
    m_daylightLights.clear();
    m_scene.each<world::LightSource, world::WorldTransform>(
        [&](entt::entity, const world::LightSource& light, const world::WorldTransform& world)
        {
            const render::PointLight point{Vec3(world.matrix[3]), light.range, light.color, light.intensity};
            if (light.daylight)
            {
                m_daylightLights.push_back(point); // follows the sky each frame (window light, world.md)
            }
            else
            {
                m_lights.push_back(point);
            }
        });
    m_indoorRoomsDirty = true; // window lights decide the rooms' daylight
    return {};
}

Result<void> Engine::setWaynet(world::WaynetData waynet)
{
    if (auto checked = world::normalizeWaynet(waynet, m_worldPath); !checked)
    {
        return checked;
    }
    m_worldFile.waynet = waynet.empty() && !m_worldFile.waynet
                             ? std::nullopt
                             : std::optional<world::WaynetData>(std::move(waynet));
    m_waynet = m_worldFile.waynet ? ai::Waynet::build(*m_worldFile.waynet) : ai::Waynet{};
    for (const auto& c : m_creatures)
    {
        c->route.reset(); // indices into the old waynet
    }
    for (auto& [id, m] : m_movers)
    {
        m.edges.reset(); // dungeon D2: worked out anew for the new edges
    }
    updateMoverBlocks();
    return {};
}

Result<void> Engine::setZones(std::vector<world::Zone> zones)
{
    for (usize i = 0; i < zones.size(); ++i)
    {
        if (auto checked = world::checkZone(zones[i], std::format("zones[{}]", i)); !checked)
        {
            return checked;
        }
    }
    m_worldFile.zones = std::move(zones); // read live: rooms (render), music, ambience, NPC rooms
    m_indoorRoomsDirty = true;
    return {};
}

Result<void> Engine::refreshScene()
{
    // Everything but the ground plate is rebuilt from the scene; models stay cached, new ones load.
    std::erase_if(m_instances,
                  [&](const SceneInstance& instance) { return instance.model != m_groundModel.get(); });
    m_sceneBounds = AABB{Vec3(1.0f), Vec3(-1.0f)};
    m_cullGridDirty = true;
    m_probesDirty = true;
    m_rain.invalidateMap(); // M17 R: the occluders changed
    m_physicsDirty = true;
    return instantiateScene();
}

std::optional<fs::Path> Engine::worldSourceFile() const
{
    return m_worldPath.empty() ? std::nullopt : m_vfs.diskPath(m_worldPath);
}

void Engine::addTool(EngineTool& tool)
{
    m_tools.push_back(&tool);
}

Result<void> Engine::initWorld()
{
    const f64 fileStart = platform::nowSeconds();
    auto path = resolveAssetArgument(m_config.world);
    auto file = path ? world::loadWorldFile(m_vfs, path.value()) : Result<world::WorldFile>(path.error());
    if (!file)
    {
        return Error{"cannot load world: " + file.error().message};
    }
    addLoadPhase("world file (read, parse)", fileStart);
    return loadWorld(path.value(), std::move(file).value(), m_config.start);
}

Result<void> Engine::loadWorld(const std::string& path, world::WorldFile file, std::string_view start)
{
    G7_PROFILE_SCOPE("load::world");
    const Stopwatch timer;
    if (auto spawned = world::spawnWorld(m_scene, file); !spawned)
    {
        return Error{"cannot load world: " + spawned.error().message};
    }
    m_waynet = file.waynet ? ai::Waynet::build(*file.waynet) : ai::Waynet{}; // M9: NPCs walk on it
    m_freepointUsers.assign(m_waynet.freepoints().size(), 0u);
    m_routineMinute = ~0ull;
    if (const auto& ref = file.terrain)
    {
        auto heightfield = world::Heightfield::load(m_vfs, *ref);
        if (!heightfield)
        {
            return Error{"cannot load world: " + heightfield.error().message};
        }
        m_heightfield = std::move(heightfield).value();
        m_hasTerrain = true;
        loadFootstepTerrain(); // M13 E: the splat weights on the CPU
        resetGrassWorld();     // M17 G1
        if (m_device)          // without one (--no-render) the terrain only collides
        {
            auto terrain = render::TerrainRenderer::create(*m_device, *m_shaders, m_heightfield.renderDesc(),
                                                           m_shadowMap.settings());
            if (!terrain)
            {
                return Error{"cannot create terrain: " + terrain.error().message};
            }
            m_terrain = std::move(terrain).value();
            G7_LOG_INFO("engine", "terrain {} ({} x {} samples, {} m cells, {} chunks)", ref->heightmap,
                        ref->width, ref->height, ref->cellSize, m_terrain.chunkCount());
            loadTerrainSurface(*ref);
        }
    }
    addLoadPhase("world (vobs, waynet, terrain)", platform::nowSeconds() - timer.elapsedSeconds());
    const f64 housesStart = platform::nowSeconds();
    if (auto instantiated = instantiateScene(); !instantiated)
    {
        return instantiated;
    }
    addLoadPhase("houses and models (instances, collision)", housesStart);
    // Without terrain a ground plate below the world; a camera overlooking the vobs (or the terrain
    // of a world without vobs).
    const bool hasVobs = m_sceneBounds.max.x >= m_sceneBounds.min.x;
    if (!hasVobs && m_hasTerrain)
    {
        const AABB area = m_heightfield.bounds();
        const Vec3 centre = area.center();
        m_camera.transform.position =
            Vec3(centre.x, m_heightfield.heightAt(centre.x, centre.z) + 60.0f, centre.z + 150.0f);
        m_camera.transform.rotation =
            lookRotation(Vec3(centre.x, m_heightfield.heightAt(centre.x, centre.z), centre.z) -
                         m_camera.transform.position);
        m_flyCamera.speed = 30.0f;
        m_flyCamera.attach(m_camera);
    }
    if (hasVobs)
    {
        const Vec3 size = m_sceneBounds.max - m_sceneBounds.min;
        const f32 radius = std::max(glm::length(size) * 0.5f, 1.0f);
        if (m_config.ground && !m_hasTerrain)
        {
            if (auto ground = addGround(std::max(radius * 8.0f, 100.0f), Vec3(0.34f, 0.31f, 0.24f),
                                        m_sceneBounds.min.y);
                !ground)
            {
                return ground;
            }
        }
        const Vec3 centre = m_sceneBounds.center();
        m_camera.transform.position = centre + glm::normalize(Vec3(0.6f, 0.5f, 1.0f)) * radius * 1.2f;
        m_camera.transform.rotation = lookRotation(centre - m_camera.transform.position);
        m_flyCamera.speed = std::clamp(radius * 0.2f, 5.0f, 50.0f);
        m_flyCamera.attach(m_camera);
    }
    if (auto started = applyStartPoint(start); !started)
    {
        return Error{"cannot load world: " + started.error().message};
    }
    m_triggers.reset();
    m_triggers.setCallback(
        [this](const world::TriggerEvent& event)
        {
            // Until scripts exist (M7) the events are logged; level changes act right away.
            const entt::entity e = m_scene.findById(event.trigger);
            G7_LOG_INFO("engine", "trigger {} {}{}{}",
                        event.kind == world::TriggerEvent::Kind::Enter ? "enter" : "leave",
                        e != entt::null ? m_scene.get<world::Vob>(e)->nameText
                                        : std::to_string(event.trigger.value),
                        event.function.empty() ? "" : " -> ", event.function);
            const world::TriggerVolume* volume =
                e != entt::null ? m_scene.get<world::TriggerVolume>(e) : nullptr;
            if (event.kind == world::TriggerEvent::Kind::Enter && volume != nullptr &&
                !volume->changeWorld.empty())
            {
                requestWorldChange(volume->changeWorld, volume->changeStart);
                if (volume->changeFall && m_pendingWorldChange && m_player.valid())
                {
                    m_pendingWorldChange->fall = m_player.velocity(); // dungeon D4: a fall goes on below
                }
            }
            if (event.kind == world::TriggerEvent::Kind::Enter && volume != nullptr && volume->teleport)
            {
                heroEnteredTeleport(*m_scene.get<world::Vob>(e), *volume->teleport); // dungeon D4
            }
            if (event.kind == world::TriggerEvent::Kind::Enter && volume != nullptr && !volume->plate)
            {
                triggerTargets(*m_scene.get<world::Vob>(e),
                               *volume); // dungeon D1 (plates send on weight, D3)
            }
            if (event.kind == world::TriggerEvent::Kind::Enter && volume != nullptr &&
                !volume->owner.empty() && m_player.valid())
            {
                // A private area (M9 part C): its owner notices.
                enteredPrivateArea(volume->owner,
                                   e != entt::null ? m_scene.get<world::Vob>(e)->nameText : "");
            }
        });
    // The player stands on the start point; it needs the collision of the world.
    m_scene.updateTransforms();
    syncPhysics();
    spawnPlayer(start);
    // Arrival: triggers the player (or camera) already stands in fire only after it left them (no
    // bouncing back through a level change next to the start point).
    const world::TriggerProbe camera{kCameraProbe, triggerProbePosition(), true};
    m_triggers.prime(m_scene, std::span(&camera, 1));
    m_scene.each<world::Vob, world::TriggerVolume>(
        [&](entt::entity, const world::Vob& vob, const world::TriggerVolume& volume)
        {
            if (!volume.changeWorld.empty() && m_triggers.isInside(vob.id, kCameraProbe))
            {
                G7_LOG_WARN("engine",
                            "{}: the start lies inside the level change {} (fires only after leaving it)",
                            path, vob.nameText);
            }
        });
    m_worldPath = path;
    m_worldFile = std::move(file);
    m_worldFile.vobs.clear(); // the scene holds them; captured again when the world is left
    m_indoorRoomsDirty = true;
    m_sceneName = m_worldFile.name.empty() ? path : m_worldFile.name;
    G7_LOG_INFO("engine", "world {}: {} vobs, {} rendered, {} models, {} lights ({:.0f} ms)", path,
                m_scene.vobCount(), m_instances.size(), m_models.size(), m_lights.size(),
                timer.elapsedSeconds() * 1000.0);
    resetSpawnStates(); // a restored world's saved state comes after this
    if (m_scripts && !m_restoringWorld)
    {
        spawnFromMarkers(); // dungeon D6: a new world's monsters (a restored one brings its own)
    }
    if (m_scripts)
    {
        const script::Value world[] = {path, m_restoringWorld};
        const f64 figuresStart = platform::nowSeconds();
        m_figureLoadTimes = {};
        m_scripts->emit("world_loaded", world);
        addLoadPhase("figures and clips (world_loaded)", figuresStart);
        addFigureLoadPhases();
    }
    return {};
}

bool Engine::shadowRedraw(u32 i) const
{
    // The near cascades every frame. The far ones (2, 3) every 2nd and 4th frame, never in the same frame:
    // their texels are large and what moves in them is far away. Sooner when their fit moved by more than 5 %
    // of its size (the camera walked or turned): the old tile would not cover the view any more.
    if (i < 2 || !m_shadowCadence)
    {
        return true;
    }
    const render::Cascade& drawn = m_cascadesDrawn[i];
    const render::Cascade& fresh = m_cascades[i];
    if (drawn.texelWorldSize != fresh.texelWorldSize || drawn.atlasRect != fresh.atlasRect)
    {
        return true; // never drawn (0), or another size
    }
    const Mat4 toDrawn = drawn.viewProjection * glm::inverse(fresh.viewProjection);
    for (const Vec2 corner : {Vec2(-1.0f, -1.0f), Vec2(1.0f, -1.0f), Vec2(-1.0f, 1.0f), Vec2(1.0f, 1.0f)})
    {
        const Vec4 p = toDrawn * Vec4(corner, 0.5f, 1.0f);
        if (glm::length(Vec2(p) / p.w - corner) > 0.1f) // NDC spans 2: 0.1 is 5 %
        {
            return true;
        }
    }
    return i == 2 ? m_frameCount % 2 == 0 : m_frameCount % 4 == 1;
}

void Engine::requestWorldChange(std::string world, std::string start)
{
    m_pendingWorldChange = PendingWorldChange{std::move(world), std::move(start)};
}

void Engine::unloadWorld()
{
    m_creatures.clear(); // they belong to the world they were put into
    m_waynet = {};
    m_dialog.reset();        // with somebody of the old world
    m_cascadesDrawn.clear(); // shadows of the old world
    m_scene.clear();
    m_instances.clear();
    m_worldItems.clear(); // items lying around belong to the world
    m_itemModels.clear();
    m_itemRest.clear();
    m_scriptModels.clear();
    m_focus.reset();
    m_pickup.reset();
    m_mobs.clear();
    m_movers.clear();
    m_plates.clear();
    m_teleports.clear();
    m_spawnStates.clear();
    m_pendingTeleport.reset();
    m_mobUse.reset();
    m_mobBodies.clear();
    m_cullGridDirty = true;
    m_rain.invalidateMap(); // M17 R: the occluders changed
    m_physicsDirty = true;
    m_lights.clear();
    m_daylightLights.clear();
    m_indoorRoomsDirty = true;
    m_terrain = {};
    m_heightfield = {};
    m_hasTerrain = false;
    resetGrassWorld();
    m_probesDirty = true;
    m_groundModel.reset();
    m_sceneBounds = AABB{Vec3(1.0f), Vec3(-1.0f)}; // empty
    m_triggers.reset();
    m_events.clear();
    removePlayer();
    m_physics.clear();
    m_water.clear();
}

void Engine::performWorldChange()
{
    const PendingWorldChange change = std::move(*m_pendingWorldChange);
    m_pendingWorldChange.reset();
    const std::string key = toLower(change.world);
    if (!m_menuMode && !m_worldPath.empty() && toLower(m_worldPath) == key)
    {
        // The hero's own world (e.g. a shaft onto a start point of the same level): a move within the world.
        // Loading it again would read it fresh from its file - gates, chests and dead monsters reset - and
        // autosave; nothing of that here.
        moveToStartInWorld(change);
        return;
    }
    // The target: as left earlier (its state kept: delta, items, mobs, NPCs, triggers; M15 part C) or from
    // its file.
    std::optional<save::WorldState> kept;
    if (const auto left = m_leftWorlds.find(key); left != m_leftWorlds.end())
    {
        kept = left->second;
    }
    auto file = worldBase(change.world);
    if (!file)
    {
        G7_LOG_WARN("engine", "level change to {} failed, staying here: {}", change.world,
                    file.error().message);
        return;
    }
    world::WorldFile target = kept ? save::applyDelta(file.value(), kept->delta) : std::move(file).value();
    // No start name: the first start point, as when a world is loaded at the start (main menu).
    const bool hasStart =
        change.start.empty() ||
        std::any_of(
            target.vobs.begin(), target.vobs.end(), [&](const world::WorldFileVob& vob)
            { return vob.type == world::VobType::Start && equalsIgnoreCase(vob.name, change.start); });
    if (!hasStart)
    {
        G7_LOG_WARN("engine", "level change to {} failed, staying here: no start point '{}'", change.world,
                    change.start);
        return;
    }

    // Keep the world we leave as it is now (not the main menu's: it is dropped after New game).
    const std::string leftPath = m_worldPath;
    std::optional<save::WorldState> leaving;
    if (!leftPath.empty() && !m_menuMode)
    {
        auto captured = captureCurrentWorld();
        if (captured)
        {
            leaving = std::move(captured).value();
            m_leftWorlds[toLower(leftPath)] = *leaving;
        }
        else
        {
            G7_LOG_WARN("engine", "{} is not kept: {}", leftPath, captured.error().message);
        }
    }

    G7_LOG_INFO("engine", "level change: {} -> {} ({})", leftPath, change.world, change.start);
    unloadWorld();
    m_restoringWorld = kept.has_value();
    auto loaded = loadWorld(change.world, std::move(target), change.start);
    m_restoringWorld = false;
    if (loaded && kept)
    {
        loaded = restoreWorldState(*kept);
        if (loaded)
        {
            refillNests(); // dungeon D6: back in the level, nests replace their dead
        }
    }
    if (!loaded)
    {
        // Not expected (the target was read and checked); go back to where we were.
        G7_LOG_ERROR("engine", "{}; returning to {}", loaded.error().message, leftPath);
        unloadWorld();
        if (leaving)
        {
            if (auto back = loadWorldState(*leaving, {}); !back)
            {
                G7_LOG_ERROR("engine", "cannot return to {}: {}", leftPath, back.error().message);
            }
        }
        return;
    }
    m_leftWorlds.erase(key); // the current world is not a left one
    // Dungeon D4: a short black instead of a loading screen; a fall goes on with its velocity, unhurt.
    m_screenFade = ScreenFade{Vec3(0.0f), 0.6f, 0.6f};
    if (change.fall && m_player.valid())
    {
        m_player.setVelocity(*change.fall);
        m_fallUnhurt = true;
        G7_LOG_INFO("engine", "arrived falling ({:.1f} m/s)", glm::length(*change.fall));
    }
    releaseUnusedModels();
    if (!m_menuMode && !m_loadJob)
    {
        autosave(); // S3: after a level change
    }
}

void Engine::moveToStartInWorld(const PendingWorldChange& change)
{
    auto start = world::findStartPoint(m_scene, change.start);
    if (!start)
    {
        G7_LOG_WARN("engine", "move in {} failed, staying here: {}", m_worldPath, start.error().message);
        return;
    }
    G7_LOG_INFO("engine", "level change into the own world {}: to {}", m_worldPath, change.start);
    if (!m_player.valid())
    {
        (void)applyStartPoint(change.start);
        return;
    }
    const Mat4 m = m_scene.worldMatrix(start.value());
    const Vec3 ahead = Vec3(m * Vec4(0.0f, 0.0f, -1.0f, 0.0f));
    teleportPlayer(Vec3(m[3]) + Vec3(0.0f, 0.05f, 0.0f), std::atan2(-ahead.x, -ahead.z));
    m_screenFade = ScreenFade{Vec3(0.0f), 0.6f, 0.6f}; // the same short black as a level change
    if (change.fall)
    {
        m_player.setVelocity(*change.fall);
        m_fallUnhurt = true;
    }
    // Arriving inside a trigger counts as already in it, as after a teleport: no bouncing back.
    const world::TriggerProbe probe{kCameraProbe, triggerProbePosition(), true};
    m_triggers.prime(m_scene, std::span(&probe, 1));
}

void Engine::releaseUnusedModels()
{
    std::set<const LoadedModel*> used{m_playerModel}; // the player figure is drawn but no instance
    if (m_figure)
    {
        for (const FigureAttachment& attachment : m_figure->attachments) // nor is what it holds
        {
            used.insert(attachment.model);
        }
    }
    for (const SceneInstance& instance : m_instances)
    {
        used.insert(instance.model);
    }
    // Item models (M8): drawn as world items, not as instances; the cache keeps them for items dropped later.
    for (const auto& [instance, model] : m_itemModels)
    {
        used.insert(model);
    }
    const usize before = m_models.size();
    std::erase_if(m_models, [&](const auto& entry) { return !used.contains(entry.second.get()); });
    if (m_models.size() != before)
    {
        G7_LOG_INFO("engine", "released {} models the new world does not use", before - m_models.size());
    }
}

Result<void> Engine::applyStartPoint(std::string_view name)
{
    auto start = world::findStartPoint(m_scene, name);
    if (!start)
    {
        return name.empty() ? Result<void>() : Result<void>(start.error()); // none: overview camera
    }
    const Mat4 world = m_scene.worldMatrix(start.value());
    m_camera.transform.position = Vec3(world[3]) + Vec3(0.0f, world::kStartEyeHeight, 0.0f);
    m_camera.transform.rotation = glm::normalize(glm::quat_cast(Mat3(
        glm::normalize(Vec3(world[0])), glm::normalize(Vec3(world[1])), glm::normalize(Vec3(world[2])))));
    m_flyCamera.speed = 10.0f;
    m_flyCamera.attach(m_camera);
    G7_LOG_INFO("engine", "start point {}", m_scene.get<world::Vob>(start.value())->nameText);
    return {};
}

void Engine::loadTerrainSurface(const world::TerrainRef& ref, bool painted)
{
    render::TerrainSurfaceDesc surface;
    surface.holes = m_heightfield.holes();
    std::vector<asset::Handle<asset::TextureData>> maps;
    std::vector<asset::Handle<asset::TextureData>> albedos;
    for (const std::string& path : ref.splatMaps)
    {
        maps.push_back(m_assets->load<asset::TextureData>(preferCooked(m_vfs, path)));
    }
    for (const world::TerrainLayerRef& layer : ref.layers)
    {
        albedos.push_back(m_assets->load<asset::TextureData>(preferCooked(m_vfs, layer.albedo)));
    }
    m_assets->waitAll();
    std::string problem;
    const auto check = [&](const asset::Handle<asset::TextureData>& handle, std::string_view path)
    {
        if (!handle.isReady() && problem.empty())
        {
            problem = std::format("'{}': {}", path, handle.error());
        }
        return handle.get();
    };
    std::vector<asset::TextureData> paintedMaps; // the editor's painted weights (M16 part F2), linear data
    if (painted && m_splatImages.size() == maps.size())
    {
        for (const asset::ImageData& image : m_splatImages)
        {
            paintedMaps.push_back(asset::textureFromImage(image, false));
        }
    }
    for (usize i = 0; i < maps.size(); ++i)
    {
        surface.splatMaps.push_back(paintedMaps.empty() ? check(maps[i], ref.splatMaps[i]) : &paintedMaps[i]);
    }
    for (usize i = 0; i < albedos.size(); ++i)
    {
        surface.layers.push_back({check(albedos[i], ref.layers[i].albedo), ref.layers[i].tile});
    }
    auto applied = problem.empty() ? m_terrain.setSurface(*m_device, surface) : Result<void>(Error{problem});
    if (!applied)
    {
        G7_LOG_WARN("engine", "terrain surface: {} - slope colours instead", applied.error().message);
        surface.splatMaps.clear();
        surface.layers.clear();
        applied = m_terrain.setSurface(*m_device, surface); // the holes alone
    }
    if (!applied)
    {
        G7_LOG_WARN("engine", "terrain holes: {}", applied.error().message);
        return;
    }
    if (m_terrain.layerCount() > 0 || m_terrain.hasHoles())
    {
        G7_LOG_INFO("engine", "terrain surface: {} layers, {}", m_terrain.layerCount(),
                    m_terrain.hasHoles() ? "with holes" : "no holes");
    }
}

Result<void> Engine::saveWorld(const fs::Path& path) const
{
    const std::string name = fs::toUtf8(path.stem()); // the file names the world
    // What the scene does not hold comes from the loaded world: terrain, waynet, zones, generator head.
    world::WorldFile file = m_worldFile;
    world::WorldFile captured = world::captureWorld(m_scene, name);
    storeDoors(captured);
    storeMovers(captured, true);
    file.name = name;
    file.nextVobId = captured.nextVobId;
    file.vobs = std::move(captured.vobs);
    if (m_hasTerrain)
    {
        file.terrain = m_heightfield.ref(); // the scene holds only vobs
    }
    if (auto written = fs::writeTextAtomic(path, world::writeWorldFile(file)); !written)
    {
        return Error{"cannot save world: " + written.error().message};
    }
    G7_LOG_INFO("engine", "saved world ({} vobs) to {}", m_scene.vobCount(), fs::toUtf8(path));
    return {};
}

void Engine::initEnvironment()
{
    // Day and night from data (data/environment.toml, world.md); the fixed dusk without the file.
    const std::string curves =
        m_config.settings.get<std::string>("time.environment", "data/environment.toml");
    if (auto cycle = world::DayCycle::load(m_vfs, curves))
    {
        m_dayCycle = std::move(cycle).value();
        G7_LOG_INFO("engine", "day and night from {} ({} keys)", curves, m_dayCycle.keys().size());
        m_indoorRoomsDirty = true; // [indoor] factors
    }
    else
    {
        G7_LOG_WARN("engine", "no day and night ({}), fixed dusk instead", cycle.error().message);
        m_dayCycle = world::DayCycle::fallback();
    }
    m_sunEnabled = m_config.sun;
    // Low warm evening sun, cool ambient and fog in the horizon colour of the dusk background, until
    // the sky and time of day (M4) drive these.
    m_environment.sunDirection = Vec3(0.6f, 0.25f, 0.4f);
    m_environment.sunColor = Vec3(1.0f, 0.72f, 0.5f);
    m_environment.sunIntensity = m_config.sun ? kSunIntensity : 0.0f;
    m_environment.ambientSky = Vec3(0.16f, 0.18f, 0.26f);
    m_environment.ambientGround = Vec3(0.07f, 0.06f, 0.05f);
    m_environment.fogColor = Vec3(0.0844f, 0.0395f, 0.0331f); // sRGB (0.32, 0.22, 0.20), the dusk horizon
    m_environment.fogStart = static_cast<f32>(m_config.settings.get<f64>("render.fog_start", 30.0));
    m_fogStart = m_environment.fogStart;
    // Default density: 90 % haze at 1200 m (the far view, render.md "Fernsicht", ends softly).
    m_environment.fogDensity = static_cast<f32>(
        m_config.settings.get<f64>("render.fog_density", render::fogDensityFor(0.9f, 1200.0f, 30.0f)));
    m_fogBaseDensity = m_environment.fogDensity;
    // Weather (M17 E1): states and schedule from data; without the file always clear.
    const std::string weatherPath = m_config.settings.get<std::string>("time.weather", "data/weather.toml");
    if (auto weather = world::Weather::load(m_vfs, weatherPath))
    {
        m_weather = std::move(weather).value();
        G7_LOG_INFO("engine", "weather from {} ({} states)", weatherPath, m_weather.states().size());
    }
    else
    {
        G7_LOG_WARN("engine", "no weather ({}), always clear", weather.error().message);
        m_weather = world::Weather::fallback();
    }
    m_weather.start(m_gameTime.clock(), m_config.randomSeed.value_or(0x5eed));
    loadSpellFx(); // M17 part G
    if (!m_config.weather.empty() && m_weather.set(m_config.weather, m_gameTime.clock(), 0.0))
    {
        m_weather.settle(); // screenshots: as if it had rained a while
    }
    else if (!m_config.weather.empty())
    {
        G7_LOG_WARN("engine", "--weather={}: no such state in {}", m_config.weather, weatherPath);
    }
    updateEnvironment();
    // Kinds of water (M17 W1): data/water.toml; without it every surface gets the built-in style.
    const std::string waterPath = m_config.settings.get<std::string>("render.water", "data/water.toml");
    if (auto bytes = m_vfs.read(waterPath))
    {
        const std::string_view text(reinterpret_cast<const char*>(bytes.value().data()),
                                    bytes.value().size());
        if (auto styles = render::WaterStyles::parse(text, waterPath))
        {
            m_waterStyles = std::move(styles).value();
        }
        else
        {
            G7_LOG_WARN("engine", "{} (built-in water)", styles.error().message);
        }
    }
    rebuildWaterSurfaces();
}

const std::vector<render::IndoorVolume>& Engine::indoorRooms() const
{
    if (!m_indoorRoomsDirty)
    {
        return m_indoorRooms;
    }
    // Each indoor box with its ambient factor (world.md "Zonen"): its daylight, else from the window lights.
    std::vector<Vec3> windows;
    windows.reserve(m_daylightLights.size());
    for (const render::PointLight& l : m_daylightLights)
    {
        windows.push_back(l.position);
    }
    const std::vector<f32> factors = world::indoorDaylight(
        m_worldFile.zones, windows, m_dayCycle.indoorAmbient(), m_dayCycle.indoorAmbientWindowless());
    m_indoorRooms.clear();
    for (usize i = 0; i < m_worldFile.zones.size(); ++i)
    {
        const world::Zone& z = m_worldFile.zones[i];
        if (z.box && z.type == "indoor") // music and ambient zones have boxes too (M13)
        {
            m_indoorRooms.push_back(
                {z.box->center, z.box->halfExtents, glm::radians(z.box->yawDegrees), factors[i]});
        }
    }
    m_indoorRoomsDirty = false;
    ++m_indoorRoomsGeneration;
    return m_indoorRooms;
}

std::vector<render::IndoorVolume> Engine::nearestIndoorVolumes(const Vec3& point) const
{
    std::vector<std::pair<f32, render::IndoorVolume>> rooms;
    for (const render::IndoorVolume& v : indoorRooms())
    {
        rooms.emplace_back(glm::length(v.center - point), v);
    }
    const usize count = std::min<usize>(rooms.size(), render::kMaxIndoorVolumes);
    std::partial_sort(rooms.begin(), rooms.begin() + static_cast<std::ptrdiff_t>(count), rooms.end(),
                      [](const auto& a, const auto& b) { return a.first < b.first; });
    std::vector<render::IndoorVolume> nearest;
    for (usize i = 0; i < count; ++i)
    {
        nearest.push_back(rooms[i].second);
    }
    return nearest;
}

std::vector<render::PointLight> Engine::daylightLights() const
{
    std::vector<render::PointLight> out;
    if (m_daylightLights.empty())
    {
        return out;
    }
    const auto luminance = [](const Vec3& c) { return 0.2126f * c.r + 0.7152f * c.g + 0.0722f * c.b; };
    const Vec3 sky = m_dayCycle.evaluate(m_gameTime.hourOfDay(), m_fogBaseDensity).environment.ambientSky;
    const Vec3 noon = m_dayCycle.evaluate(12.0f, m_fogBaseDensity).environment.ambientSky;
    const f32 brightness =
        luminance(noon) > 1e-5f ? std::clamp(luminance(sky) / luminance(noon), 0.0f, 1.5f) : 0.0f;
    const f32 peak = std::max({sky.r, sky.g, sky.b});
    const Vec3 colour = peak > 1e-5f ? sky / peak : Vec3(1.0f);
    for (render::PointLight l : m_daylightLights)
    {
        l.color = colour;
        l.intensity *= brightness;
        out.push_back(l);
    }
    return out;
}

void Engine::updateRainMap()
{
    // The occluders seen from above: terrain and the solid instances inside the map's square.
    m_rain.beginMap(*m_device, m_camera.transform.position);
    render::Cascade view;
    view.viewProjection = m_rain.mapViewProjection();
    const Frustum volume = Frustum::fromViewProjection(view.viewProjection);
    m_cullCandidates.clear();
    m_cullGrid.query(volume, m_camera.transform.position, 0.0f, m_cullCandidates);
    m_rainItems.clear();
    for (const u32 index : m_cullCandidates)
    {
        const SceneInstance& instance = m_instances[index];
        if (instance.model == m_groundModel.get() || !instance.solid || !volume.intersects(instance.bounds))
        {
            continue;
        }
        if (m_multiDraw)
        {
            m_rainItems.push_back({&instance.model->mesh, &instance.model->materials, instance.transform,
                                   instance.bounds, instance.lod});
        }
        else
        {
            m_meshRenderer.drawShadow(*m_device, instance.model->mesh, instance.model->materials,
                                      instance.transform, view, instance.lod);
        }
    }
    if (m_multiDraw)
    {
        m_meshRenderer.drawShadowBatched(*m_device, m_rainItems, view);
    }
    if (m_hasTerrain)
    {
        m_terrain.setMaxDistance(0.0f);
        m_terrain.drawShadow(*m_device, view, m_camera.transform.position);
    }
    m_rain.endMap();
}

void Engine::drawRain(u32 width, u32 height)
{
    const world::WeatherSample weather = weatherNow();
    m_rainDrawn = 0;
    if (!m_weatherVisible || weather.rain <= 0.0f || cameraWater() != nullptr) // under water no streaks (W3)
    {
        return;
    }
    render::RainFrame frame;
    frame.rain = weather.rain;
    // Slanted with the wind (M17 W): its direction, about 4 m/s at full strength.
    frame.wind = weather.windDirection * (4.0f * weather.wind);
    frame.time = static_cast<f32>(std::fmod(m_rainTime, 3600.0));
    frame.light = m_environment.ambientSky + m_environment.sunColor * m_environment.sunIntensity * 0.3f;
    frame.quality = m_rainQuality;
    m_device->bindFramebuffer(&m_sceneTarget.framebuffer());
    m_device->setViewport(0, 0, width, height);
    m_passTimes.begin(*m_device, "rain");
    m_rainDrawn = m_rain.draw(*m_device, m_camera, frame);
    m_passTimes.end(*m_device);
}

void Engine::updateWeather()
{
    // M17 E1: no change during a dialogue (decision 4); the scripts hear of each change.
    for (const auto& [from, to] : m_weather.update(m_gameTime.clock(), inDialog()))
    {
        G7_LOG_INFO("engine", "weather: {} -> {}", from, to);
        if (m_scripts)
        {
            const script::Value args[] = {from, to};
            m_scripts->emit("weather_changed", args);
        }
    }
    // M17 G: lightning in a thunderstorm, its thunder after the time the sound needs.
    const f64 step = m_fixedStep.step();
    m_stormClock += step;
    const f64 gameMinutes = m_gameTime.secondsPerMinute() > 0.0 ? step / m_gameTime.secondsPerMinute() : 0.0;
    if (auto flash = m_storm.step(gameMinutes, weatherNow().lightning, m_stormClock))
    {
        m_flash = *flash;
        ++m_flashCount;
        thunder(*flash);
    }
}

void Engine::thunder(const world::Lightning& flash)
{
    if (!m_audio)
    {
        return;
    }
    const auto def = m_soundDefs.find(flash.distance < 1000.0f ? "thunder_near" : "thunder_far");
    if (def == m_soundDefs.end())
    {
        return;
    }
    for (const std::string& file : def->second.files)
    {
        if (!m_audio->hasClip(file))
        {
            if (auto bytes = m_vfs.read(file))
            {
                (void)m_audio->addClip(file, bytes.value());
            }
        }
    }
    const f32 delay = world::thunderDelay(flash.distance);
    if (auto id = m_audio->play(def->second, std::nullopt, delay))
    {
        m_audio->setVolume(id.value(), world::lightningStrength(flash.distance));
        m_lastThunderDelay = delay;
    }
}

render::WindFrame Engine::windNow() const
{
    const world::WeatherSample weather = weatherNow();
    render::WindFrame frame;
    frame.direction = weather.windDirection;
    frame.strength = m_windEnabled ? weather.wind : 0.0f;
    frame.gusts = weather.gusts;
    frame.time = static_cast<f32>(m_windTime);
    return frame;
}

void Engine::drawDistortion()
{
    // M17 V: effects with `distort` write screen offsets, read by the post pass. Off, or none in sight: the
    // pass is skipped and the picture is the same as without.
    m_distortionDrawn = 0;
    m_postSettings.distortion = nullptr;
    m_wobbleSeconds = std::max(0.0f, m_wobbleSeconds - static_cast<f32>(m_frameSeconds));
    m_postSettings.wobble = m_spellDistortion ? m_wobbleSeconds / render::kWobbleSeconds : 0.0f;
    m_postSettings.wobbleTime = static_cast<f32>(std::fmod(m_rainTime, 3600.0));
    if (!m_spellDistortion || !m_particleRenderer || m_particles.emitterCount() == 0)
    {
        return;
    }
    m_distortParticles.clear();
    m_particles.collectDistortion(m_distortParticles);
    if (m_distortParticles.empty())
    {
        return;
    }
    m_passTimes.begin(*m_device, "distort");
    if (auto began = m_distortion.begin(*m_device, m_sceneTarget); began)
    {
        m_particleRenderer->drawDistortion(*m_device, m_camera, m_distortParticles);
        m_distortionDrawn = static_cast<u32>(m_distortParticles.size());
        m_postSettings.distortion = &m_distortion.texture();
    }
    else
    {
        G7_LOG_WARN("engine", "distortion: {}", began.error().message);
    }
    m_passTimes.end(*m_device);
}

f32 Engine::wobble() const noexcept
{
    return m_spellDistortion ? m_wobbleSeconds / render::kWobbleSeconds : 0.0f;
}

f32 Engine::lightningNow() const noexcept
{
    if (!m_flash || !m_weatherVisible)
    {
        return 0.0f;
    }
    return world::lightningBrightness(static_cast<f32>(m_stormClock - m_flash->start), m_flash->flickers) *
           world::lightningStrength(m_flash->distance);
}

void Engine::updateEnvironment()
{
    // Dungeon D7b: a world with its own `environment` has no sky, time of day or weather to see.
    const bool ownEnvironment = m_worldFile.environment.has_value();
    world::DaySample sample = ownEnvironment ? world::fixedEnvironment(*m_worldFile.environment)
                                             : m_dayCycle.evaluate(m_gameTime.hourOfDay(), m_fogBaseDensity);
    if (!ownEnvironment)
    {
        sample.environment.fogStart = m_fogStart;
        m_weather.apply(sample, m_gameTime.clock()); // M17 E1: clouds, rain and fog over the time of day
    }
    m_rainTime += m_frameSeconds;
    m_windTime = std::fmod(m_windTime + m_frameSeconds, 3600.0);
    const render::WindFrame wind = windNow(); // M17 W: vegetation, signs, smoke
    m_meshRenderer.setWind(wind);
    m_particles.setWind(wind);
    // M17 N: wet surfaces outside (the rain map tells outside from under a roof), puddles at rain quality
    // high.
    sample.environment.wetness = m_weatherVisible ? weatherNow().wetness : 0.0f;
    sample.environment.puddles = m_rainQuality == render::RainQuality::High;
    sample.environment.hasRainMap = m_rain.mapValid();
    sample.environment.rainMapViewProjection = m_rain.mapViewProjection();
    m_meshRenderer.setRainMap(m_rain.mapValid() ? &m_rain.map() : nullptr);
    m_bloomSettings.threshold = sample.bloomThreshold; // M17 P1: by the time of day
    m_bloomSettings.intensity = sample.bloomIntensity;
    // M17 G: a flash lights the sky, the fog and everything under the open sky for a moment.
    if (const f32 flash = lightningNow(); flash > 0.0f)
    {
        sample.environment.ambientSky += Vec3(0.75f, 0.8f, 1.0f) * (1.1f * flash);
        sample.environment.ambientGround += Vec3(0.5f, 0.52f, 0.6f) * (0.5f * flash);
        sample.environment.fogColor += Vec3(0.3f, 0.33f, 0.4f) * flash;
        sample.sky.zenith += Vec3(0.35f, 0.4f, 0.55f) * flash;
    }
    m_environment = sample.environment;
    // Dungeon D7b: a fog zone at the camera (a misty crypt) takes over the fog, fading in at its edge.
    f32 fogWeight = 0.0f;
    if (const world::Zone* fog = world::fogZoneAt(m_worldFile.zones, m_camera.transform.position, fogWeight);
        fog != nullptr && fogWeight > 0.0f)
    {
        world::applyZoneFog(m_environment, *fog->fog, fogWeight);
    }
    // Rooms (zones of type indoor, world.md): the nearest to the camera get their ambient factor.
    m_environment.indoor = nearestIndoorVolumes(m_camera.transform.position);
    if (!m_sunEnabled)
    {
        m_environment.sunIntensity = 0.0f;
    }
    m_sky = sample.sky;
    m_environment.skyZenith = m_sky.zenith; // M17 windows F1: glass mirrors the sky
    m_environment.windowReflections = m_windowReflections;
    // M17 windows F1b: lit windows at night (rooms by their lights, other houses by chance and the hour).
    m_environment.windowsAwake = render::windowsAwake(m_gameTime.hourOfDay());
    m_environment.windowGlowNight = ownEnvironment ? 0.0f : render::windowGlowNight(m_sky.sunDirection.y);
    m_environment.glassTime = static_cast<f32>(std::fmod(m_waterTime, 3600.0));
    updateGrading(sample.grading);
    m_waterTime += m_frameSeconds;
}

render::Grading Engine::gradingAt(const render::Grading& timeOfDay, const Vec3& point) const
{
    // M17 P2 (decision 3): zones override the time of day - music, then ambient, then indoor (strongest);
    // [zone.innen] stands for every indoor zone without an entry of its own.
    render::Grading grading = timeOfDay;
    for (const char* type : {"music", "ambient", "indoor"})
    {
        const auto zone = zoneAt(type, point);
        if (!zone)
        {
            continue;
        }
        const render::GradingOverride* over = m_dayCycle.zoneGrading(*zone);
        if (over == nullptr && std::string_view(type) == "indoor")
        {
            over = m_dayCycle.zoneGrading("innen");
        }
        if (over != nullptr)
        {
            grading = render::applyOverride(grading, *over);
        }
    }
    return grading;
}

void Engine::updateGrading(const render::Grading& timeOfDay)
{
    const render::Grading target = gradingAt(timeOfDay, m_camera.transform.position);
    if (!m_gradingStarted)
    {
        m_grading = target; // the first frame: no fade in
        m_gradingStarted = true;
    }
    else
    {
        // A zone change fades over kGradingFadeSeconds (decision 3: 1.5 s).
        const f32 step = std::clamp(static_cast<f32>(m_frameSeconds) / kGradingFadeSeconds, 0.0f, 1.0f);
        m_grading = render::mixGrading(m_grading, target, step);
    }
    m_postSettings.grading.reset();
    if (m_config.settings.get<bool>("render.grading", true))
    {
        m_postSettings.grading = m_grading;
    }
}

void Engine::renderScene(u32 width, u32 height)
{
    m_device->beginFrame(width, height, kClearColor); // stats, window cleared
    m_passTimes.collect(*m_device);                   // GPU times of earlier frames (M17)
    if (auto resized = m_sceneTarget.resize(*m_device, width, height); !resized)
    {
        G7_LOG_ERROR("engine", "{}", resized.error().message);
        return;
    }
    m_camera.aspect = height > 0 ? static_cast<f32>(width) / static_cast<f32>(height) : 1.0f;
    updateEnvironment(); // light, fog and sky at the current game time

    m_meshRenderer.beginFrame(); // the batched passes of this frame (probe faces first)
    updateCullGrid();
    // M17 windows F2: due probe faces (with the shadows of the last frame), the finished probes for the
    // glass.
    const bool probes = m_probes.ready();
    if (probes)
    {
        m_passTimes.begin(*m_device, "probes");
    }
    {
        const bool sun = !m_cascades.empty() && m_environment.sunIntensity > 0.0f;
        const render::ShadowFrame lastShadows{&m_shadowMap, m_cascades, &m_camera, false, 0.0f, false};
        updateReflectionProbes(sun ? &lastShadows : nullptr);
    }
    if (probes)
    {
        m_passTimes.end(*m_device);
    }

    // Scene into the linear HDR target: background, then meshes (after their shadow pass).
    m_passTimes.begin(*m_device, "scene");
    drawScene(width, height);
    m_passTimes.end(*m_device);
    // M17 windows F3: the next frame's glass mirrors this one (high only).
    const bool history = m_windowReflections == render::WindowReflections::High && m_probeGlass;
    if (history)
    {
        m_passTimes.begin(*m_device, "glass");
    }
    captureScreenHistory(width, height);
    if (history)
    {
        m_passTimes.end(*m_device);
    }
    drawRain(width, height); // M17 R
    drawDistortion();        // M17 V: offsets of spells and big fires

    // Under water (M17 W3): tint, fog and wavering in the post pass; no bloom (the glow of the sun above).
    updateUnderwater();

    // Bloom from the HDR scene (M17 P1), then tonemap into the window.
    m_postSettings.bloom = nullptr;
    m_postSettings.bloomIntensity = 0.0f;
    if (m_bloomSettings.enabled && m_bloomSettings.intensity > 0.0f && !m_postSettings.underwater)
    {
        if (auto resized = m_bloom.resize(*m_device, width, height, m_bloomSettings.levels); resized)
        {
            m_passTimes.begin(*m_device, "bloom");
            m_bloom.render(*m_device, m_sceneTarget.color(), m_bloomSettings);
            m_passTimes.end(*m_device);
            m_postSettings.bloom = m_bloom.result();
            m_postSettings.bloomIntensity = m_bloomSettings.intensity;
        }
    }
    m_device->bindFramebuffer(nullptr);
    m_passTimes.begin(*m_device, "post");
    m_post.apply(*m_device, m_sceneTarget, width, height, m_postSettings);
    m_passTimes.end(*m_device);

    // Debug drawing on top, depth-tested against the scene.
    if (m_debugOverlay || (m_figure && m_figure->showSockets) || noticeVisible())
    {
        if (m_debugOverlay)
        {
            addDebugOverlay(width, height);
        }
        drawPlayerSockets(); // also without the overlay (debug UI, "Animation")
        drawNotice(height);  // fly mode hint, "position copied" ...
        m_debugRenderer.render(*m_device, m_debugDraw, m_camera, &m_sceneTarget.depth(), width, height);
    }
    captureThumbnail(width, height); // for a save game: the scene without the UI (M15 part D)
    // The game UI over the scene, ImGui last, on top of everything.
    drawGameUi(width, height);
    if (m_debugUiFrame)
    {
        m_debugUi.endFrame(m_device.get());
        m_debugUiFrame = false;
    }
}

void Engine::updateCullGrid()
{
    if (m_cullGridDirty)
    {
        std::vector<AABB> bounds;
        bounds.reserve(m_instances.size());
        std::vector<AABB> farBounds;
        m_farInstances.clear();
        for (u32 i = 0; i < m_instances.size(); ++i)
        {
            const AABB& b = m_instances[i].bounds;
            bounds.push_back(b);
            // The far view (render.md "Fernsicht") looks only at the big ones: a grid of their own, coarser.
            if (glm::length(b.max - b.min) * 0.5f >= m_cullSettings.farRadius)
            {
                farBounds.push_back(b);
                m_farInstances.push_back(i);
            }
        }
        m_cullGrid.build(bounds);
        m_farCullGrid.build(farBounds, 128.0f);
        m_cullGridDirty = false;
    }
}

void Engine::drawScene(u32 width, u32 height)
{
    G7_PROFILE_SCOPE("render::scene (culling, shadows, main)");
    // Indoors (the camera in a room, world.md "Zonen") the world outside shows only through windows and the
    // door: nothing beyond indoor_view_distance (render.md "Innenräume") - and casts no shadow -, and the
    // sun's shadows (through the windows) end at indoor_shadow_distance; beyond it the rooms get no sun.
    m_frameCull = m_cullSettings;
    m_frameShadowCull = m_cullSettings;
    m_frameShadowCull.farDistance = 0.0f; // the far view casts no shadows (beyond every cascade)
    const bool inside = m_indoorViewDistance > 0.0f &&
                        render::indoorAmount(m_camera.transform.position, m_environment.indoor, 0.0f) > 0.5f;
    const auto limited = [](f32 distance, f32 limit)
    { return distance > 0.0f ? std::min(distance, limit) : limit; };
    f32 shadowRange = 0.0f; // 0: to the last cascade's end
    if (inside)
    {
        m_frameCull.viewDistance = limited(m_frameCull.viewDistance, m_indoorViewDistance);
        m_frameCull.farDistance = 0.0f; // indoors: no far view through the windows
        m_frameShadowCull.viewDistance = m_frameCull.viewDistance;
        shadowRange = limited(m_frameCull.viewDistance, std::max(m_indoorShadowDistance, 0.1f));
    }
    updateRoomCulling(inside);
    // Shadow pass: every caster whose bounds reach a cascade's light volume (which extends towards
    // the sun, so casters outside the view still count). The flat ground plate cannot shadow
    // anything; terrain can (hills shade valleys).
    updateGrass(); // M17 G1: new tiles around the camera (high: they cast shadows)
    render::ShadowFrame shadowFrame;
    const bool sunShadows = (!m_instances.empty() || m_hasTerrain) && m_environment.sunIntensity > 0.0f;
    prepareCreaturePoses(sunShadows); // M17 perf C2: poses and skinning palettes of the figures, in parallel
    if (sunShadows)
    {
        m_cascades = render::computeCascades(m_camera, m_environment.sunDirection, m_shadowMap.settings());
        if (m_cascadesDrawn.size() != m_cascades.size())
        {
            m_cascadesDrawn.assign(m_cascades.size(), render::Cascade{});
        }
        m_shadowMap.begin(*m_device);
        m_terrain.setMaxDistance(inside ? m_frameShadowCull.viewDistance : 0.0f);
        for (u32 i = 0; i < m_cascades.size(); ++i)
        {
            // Indoors a cascade that starts beyond the shadow range shades nothing: it and all farther ones
            // are dropped. Kept with the tile's old fit instead, a cascade never drawn (all zero) made the
            // shadow distance 0 - the sun everywhere, even in a windowless cellar.
            if (inside && i > 0 && m_cascades[i].splitNear > shadowRange)
            {
                m_cascades.resize(i);
                break;
            }
            if (!shadowRedraw(i))
            {
                m_cascades[i] = m_cascadesDrawn[i]; // shade with what the tile holds
                continue;
            }
            m_cascadesDrawn[i] = m_cascades[i];
            ++m_cascadeDraws[std::min<u32>(i, 3)];
            G7_PROFILE_SCOPE("render::shadow cascade");
            m_shadowMap.beginCascade(*m_device, i);
            const Frustum volume = Frustum::fromViewProjection(m_cascades[i].viewProjection);
            m_cullCandidates.clear();
            m_cullGrid.query(volume, m_camera.transform.position, 0.0f, m_cullCandidates);
            m_drawItems.clear();
            for (const u32 index : m_cullCandidates)
            {
                // What the main pass hides (distance, size, far rooms) casts no shadow either.
                const SceneInstance& instance = m_instances[index];
                if (hiddenInRoom(instance))
                {
                    ++m_culledIndoorShadow;
                    continue;
                }
                if (instance.model != m_groundModel.get() && instance.solid &&
                    render::castsShadowInCascade(instance.bounds, instance.sizeCullable, i) &&
                    volume.intersects(instance.bounds) &&
                    render::cullByDistance(instance.bounds, m_camera.transform.position, m_frameShadowCull,
                                           instance.sizeCullable) == render::CullResult::Kept)
                {
                    if (m_multiDraw)
                    {
                        m_drawItems.push_back({&instance.model->mesh, &instance.model->materials,
                                               instance.transform, instance.bounds, instance.lod});
                    }
                    else
                    {
                        m_meshRenderer.drawShadow(*m_device, instance.model->mesh, instance.model->materials,
                                                  instance.transform, m_cascades[i], instance.lod);
                    }
                }
            }
            appendItemDraws(volume, true, i);
            if (m_multiDraw)
            {
                m_meshRenderer.drawShadowBatched(*m_device, m_drawItems, m_cascades[i]);
            }
            if (m_hasTerrain)
            {
                m_terrain.drawShadow(*m_device, m_cascades[i], m_camera.transform.position);
            }
            if (i == 0)
            {
                drawGrassShadow(m_cascades[i]); // quality high only
            }
            drawPlayer(true, i);
            drawCreatures(true, i);
        }
        shadowFrame = {&m_shadowMap, m_cascades, &m_camera, m_shadowDebug, shadowRange, inside};
    }
    // M17 R: the rain map (depth from above) anew when it rains and the camera moved on.
    const world::WeatherSample rainNow = weatherNow();
    if (m_weatherVisible && (rainNow.rain > 0.0f || rainNow.wetness > 0.0f) &&
        m_rain.mapStale(m_camera.transform.position))
    {
        updateRainMap();
    }
    updateReflectionProbes(shadowFrame.map
                               ? &shadowFrame
                               : nullptr); // M17 windows F2: due faces, the finished probes for the glass

    m_device->bindFramebuffer(&m_sceneTarget.framebuffer());
    m_device->setViewport(0, 0, width, height);
    m_device->clear(Vec4(0.0f, 0.0f, 0.0f, 1.0f), 0.0f);
    const Frustum view = m_camera.frustum();
    // M17 P3: with ambient occlusion first the depth of the opaque world (terrain, objects, items), the
    // occlusion from it, then the main pass on that depth. Without it none of this runs (no cost).
    const bool ssao =
        m_ssaoEnabled && m_ssao.ready() && m_multiDraw && (!m_instances.empty() || m_hasTerrain);
    m_environment.ambientOcclusion = 0.0f;
    m_meshRenderer.setAmbientOcclusion(nullptr);
    if (ssao)
    {
        m_passTimes.end(*m_device); // "scene": shadows
        m_passTimes.begin(*m_device, "depth");
        cullInstances(view);
        appendItemDraws(view, false, 0);
        if (m_hasTerrain)
        {
            m_terrain.setMaxDistance(inside ? m_frameCull.viewDistance : 0.0f);
            m_terrain.drawDepth(*m_device, m_camera);
        }
        m_meshRenderer.drawDepthBatched(*m_device, m_drawItems, m_camera);
        m_passTimes.end(*m_device);
        m_passTimes.begin(*m_device, "ssao");
        if (auto resized = m_ssao.resize(*m_device, width, height); resized)
        {
            m_ssao.render(*m_device, m_sceneTarget.depth(), m_camera, m_ssaoSettings);
        }
        m_passTimes.end(*m_device);
        m_passTimes.begin(*m_device, "shading");
        m_device->bindFramebuffer(&m_sceneTarget.framebuffer());
        m_device->setViewport(0, 0, width, height);
        if (m_ssao.result() != nullptr)
        {
            m_environment.ambientOcclusion = 1.0f; // the strength is in the occlusion itself
            m_environment.viewportTexel =
                Vec2(1.0f / static_cast<f32>(width), 1.0f / static_cast<f32>(height));
            m_meshRenderer.setAmbientOcclusion(m_ssao.result());
        }
    }
    drawBackground(m_camera);
    if (m_instances.empty() && !m_hasTerrain)
    {
        return;
    }

    // Main pass: terrain (culled and detailed per chunk), then the instances inside the view frustum.
    // The world's lights, daylight through windows and the effects' lights (fire, magic; M12).
    // Not all of them: the effects (the torch too) always, then the nearest visible ones up to the budget.
    {
        std::vector<render::PointLight> effectLights;
        m_particles.lights(effectLights);
        const std::vector<render::PointLight> carried = creatureLights(); // monsters' crystals, lanterns
        effectLights.insert(effectLights.end(), carried.begin(), carried.end());
        // The light spell's orb is pinned: never pushed out by other lights, in the frame or on any object.
        std::vector<render::PointLight> pinned;
        if (const auto orb = lightOrbLight(); orb && orb->intensity > 0.0f)
        {
            pinned.push_back(*orb);
        }
        render::selectFrameLights(pinned, effectLights, m_lights, daylightLights(),
                                  m_camera.transform.position, m_camera.frustum(), m_lightBudget,
                                  m_frameLights);
    }
    m_meshRenderer.setLighting(*m_device, m_environment, m_frameLights,
                               shadowFrame.map ? &shadowFrame : nullptr);
    if (m_hasTerrain)
    {
        m_meshRenderer.bindLighting(*m_device);
        m_terrain.setMaxDistance(inside ? m_frameCull.viewDistance : 0.0f);
        m_terrain.draw(*m_device, m_camera, &m_frameLights);
    }
    if (!ssao)
    {
        cullInstances(view); // without a prepass (multi-draw off: draws the instances right away)
        appendItemDraws(view, false, 0);
    }
    // The player before the batched pass: that one ends with the translucent water, which must lie over
    // the figure's parts below the surface.
    drawPlayer(false, 0);
    drawProjectiles(); // arrows and bolts in flight (M11)
    drawCreatures(false, 0);
    if (m_multiDraw)
    {
        m_meshRenderer.drawBatched(*m_device, m_drawItems, m_camera);
    }
    m_passTimes.end(*m_device); // "scene" (or "shading") without grass, water and effects
    m_passTimes.begin(*m_device, "grass");
    drawGrass(); // M17 G1: after the opaque scene (blades hidden behind it cost little)
    m_passTimes.end(*m_device);
    m_passTimes.begin(*m_device, "water");
    drawWater(); // M17 W1: after the opaque scene and the sky, before the particles
    m_passTimes.end(*m_device);
    m_passTimes.begin(*m_device, "effects");
    drawEffects(); // particles over the opaque scene, depth-tested (M12)
}

void Engine::drawBackground(const render::Camera& camera)
{
    m_backgroundProgram->setUniform("uInverseViewProjection", glm::inverse(camera.viewProjection()));
    m_backgroundProgram->setUniform("uCameraPosition", camera.transform.position);
    m_backgroundProgram->setUniform("uHorizonColor", m_environment.fogColor);
    m_backgroundProgram->setUniform("uZenithColor", m_sky.zenith);
    m_backgroundProgram->setUniform("uSunDirection", m_sky.sunDirection);
    m_backgroundProgram->setUniform("uSunColor", m_sky.sunColor);
    m_backgroundProgram->setUniform("uMoonDirection", m_sky.moonDirection);
    m_backgroundProgram->setUniform("uMoon", m_sky.moon);
    m_backgroundProgram->setUniform("uStars", m_sky.stars);
    // M17 G: the bolt of a near or middle flash (decision 8: rarely seen), in its direction above the
    // horizon.
    Vec4 bolt(0.0f);
    if (m_flash && m_weatherVisible && m_flash->distance < kBoltDistance)
    {
        const f32 brightness =
            world::lightningBrightness(static_cast<f32>(m_stormClock - m_flash->start), m_flash->flickers);
        bolt = Vec4(m_flash->azimuth, brightness, static_cast<f32>(m_flashCount % 97u),
                    0.3f + 0.35f * (1.0f - m_flash->distance / kBoltDistance)); // nearer: taller
    }
    m_backgroundProgram->setUniform("uBolt", bolt);
    m_device->bindPipeline(m_backgroundPipeline);
    m_device->draw(3); // fullscreen triangle from gl_VertexID
}

void Engine::cullInstances(const Frustum& view)
{
    G7_PROFILE_SCOPE("render::culling");
    m_visibleInstances = 0;
    m_lodCounts = {};
    m_culledFar = 0;
    m_culledSmall = 0;
    m_culledIndoor = 0;
    m_cullCandidates.clear();
    m_cullGrid.query(view, m_camera.transform.position, m_frameCull.viewDistance, m_cullCandidates);
    m_culledFarView = 0;
    const usize nearCount = m_cullCandidates.size(); // after these: the far view's
    if (m_frameCull.farDistance > m_frameCull.viewDistance && m_frameCull.viewDistance > 0.0f)
    {
        // Far view: the big objects beyond the view distance (those nearer came from the grid above).
        m_farCandidates.clear();
        m_farCullGrid.query(view, m_camera.transform.position, m_frameCull.farDistance, m_farCandidates);
        for (const u32 far : m_farCandidates)
        {
            const u32 index = m_farInstances[far];
            if (render::distanceTo(m_instances[index].bounds, m_camera.transform.position) >
                m_frameCull.viewDistance)
            {
                m_cullCandidates.push_back(index);
            }
        }
    }
    m_drawItems.clear();
    for (usize c = 0; c < m_cullCandidates.size(); ++c)
    {
        const u32 index = m_cullCandidates[c];
        SceneInstance& instance = m_instances[index];
        if (hiddenInRoom(instance))
        {
            ++m_culledIndoor;
            continue;
        }
        const render::CullResult cull = render::cullByDistance(instance.bounds, m_camera.transform.position,
                                                               m_frameCull, instance.sizeCullable);
        if (cull == render::CullResult::KeptFar && c < nearCount)
        {
            continue; // a big one beyond the view distance in a near cell: the far list has it
        }
        m_culledFar += cull == render::CullResult::TooFar ? 1 : 0;
        m_culledSmall += cull == render::CullResult::TooSmall ? 1 : 0;
        const bool far = cull == render::CullResult::KeptFar;
        if ((cull == render::CullResult::Kept || far) && view.intersects(instance.bounds))
        {
            // Level of detail by the distance to the centre of the bounds (with hysteresis); the far view
            // always the lowest.
            instance.lod =
                far ? 2u
                    : render::selectLod(glm::length(instance.bounds.center() - m_camera.transform.position),
                                        instance.lod, m_lodSettings,
                                        glm::length(instance.bounds.max - instance.bounds.min) * 0.5f);
            m_culledFarView += far ? 1 : 0;
            ++m_lodCounts[std::min<u32>(instance.lod, 2)];
            if (m_multiDraw)
            {
                m_drawItems.push_back({&instance.model->mesh, &instance.model->materials, instance.transform,
                                       instance.bounds, instance.lod});
            }
            else
            {
                m_meshRenderer.draw(*m_device, instance.model->mesh, instance.model->materials,
                                    instance.transform, m_camera, -1, instance.lod);
            }
            ++m_visibleInstances;
        }
    }
}

void Engine::updateRoomCulling(bool cameraInside)
{
    // Furniture of rooms (render.md "Innenräume"): which indoor boxes wholly hold each instance, found again
    // when the instances or the rooms changed.
    const std::vector<render::IndoorVolume>& rooms = indoorRooms();
    if (m_instanceRoomsGeneration != m_indoorRoomsGeneration)
    {
        m_instanceRooms.clear();
        std::vector<u32> held;
        usize furniture = 0;
        for (SceneInstance& instance : m_instances)
        {
            instance.roomFirst = static_cast<u32>(m_instanceRooms.size());
            instance.roomCount = 0;
            if (rooms.empty() || instance.model == m_groundModel.get() ||
                !render::roomsHolding(instance.bounds, rooms, held))
            {
                continue;
            }
            m_instanceRooms.insert(m_instanceRooms.end(), held.begin(), held.end());
            instance.roomCount = static_cast<u32>(held.size());
            ++furniture;
        }
        m_instanceRoomsGeneration = m_indoorRoomsGeneration;
        if (furniture > 0)
        {
            G7_LOG_INFO("engine", "{} of {} objects lie wholly in rooms (drawn from {} m or inside)",
                        furniture, m_instances.size(), m_indoorCullDistance);
        }
    }
    // Only with the camera in no room: a far room's furniture cannot show through its windows.
    m_culledIndoorShadow = 0;
    m_cullRooms = m_indoorCullDistance > 0.0f && !cameraInside && !m_instanceRooms.empty();
    if (m_cullRooms)
    {
        m_roomFar.resize(rooms.size());
        const std::span<const render::IndoorVolume> all(rooms);
        for (usize i = 0; i < rooms.size(); ++i)
        {
            m_roomFar[i] = render::indoorAmount(m_camera.transform.position, all.subspan(i, 1),
                                                m_indoorCullDistance) <= 0.0f
                               ? 1
                               : 0;
        }
    }
}

bool Engine::hiddenInRoom(const SceneInstance& instance) const noexcept
{
    if (!m_cullRooms || instance.roomCount == 0)
    {
        return false;
    }
    for (u32 k = 0; k < instance.roomCount; ++k)
    {
        if (m_roomFar[m_instanceRooms[instance.roomFirst + k]] == 0)
        {
            return false;
        }
    }
    return true;
}

void Engine::rebuildWaterSurfaces()
{
    m_waterSurfaces.clear();
    for (const world::WaterBody& body : m_water.bodies())
    {
        m_waterSurfaces.push_back({Vec3(body.centre.x, body.surface(), body.centre.z), body.yaw,
                                   Vec2(body.halfExtents.x, body.halfExtents.z),
                                   &m_waterStyles.style(body.kind)});
    }
}

const world::WaterBody* Engine::cameraWater() const noexcept
{
    return m_water.submergedIn(m_camera.transform.position);
}

void Engine::updateUnderwater()
{
    m_postSettings.underwater.reset();
    const world::WaterBody* body = cameraWater();
    if (body == nullptr)
    {
        return;
    }
    const render::WaterStyle& style = m_waterStyles.style(body->kind);
    render::Underwater water;
    water.absorption = render::underwaterAbsorption(style); // own visibility under water (W3)
    // The water's own colour, lit by the sky and the sun above (as the surface's deep colour in water.frag).
    water.fogColor =
        style.scatter * (m_environment.ambientSky + m_environment.sunColor * m_environment.sunIntensity *
                                                        std::max(m_environment.sunDirection.y, 0.0f));
    water.distortion = m_config.settings.get<bool>("render.underwater_distortion", true) ? 1.0f : 0.0f;
    water.time = static_cast<f32>(std::fmod(m_waterTime, 3600.0));
    water.inverseProjection = glm::inverse(m_camera.projection());
    m_postSettings.underwater = water;
}

void Engine::drawWater()
{
    m_waterDrawn = 0;
    if (m_waterSurfaces.empty())
    {
        return;
    }
    render::WaterFrame frame;
    frame.time = static_cast<f32>(std::fmod(m_waterTime, 3600.0));
    frame.rain = m_weatherVisible ? weatherNow().rain : 0.0f; // M17 R: rain rings
    frame.quality = m_waterQuality;
    frame.sunDirection = m_environment.sunDirection;
    frame.sunColor = m_environment.sunColor * m_environment.sunIntensity;
    frame.ambient = m_environment.ambientSky;
    frame.skyHorizon = m_environment.fogColor;
    frame.skyZenith = m_sky.zenith;
    frame.fogColor = m_environment.fogColor;
    frame.fogStart = m_environment.fogStart;
    frame.fogDensity = m_environment.fogDensity;
    frame.lights = m_frameLights.lights(); // crystals, torches, lanterns: glint and light in the water
    if (m_worldFile.environment)
    {
        // No sky (dungeon D7b): what a missed reflection shows is the rock above, in the world's ambient
        // light, not the (black) fog.
        frame.skyHorizon = frame.skyZenith =
            glm::max(m_environment.ambientSky * 0.5f, m_environment.fogColor);
    }
    m_waterDrawn = m_waterRenderer.draw(*m_device, m_sceneTarget, m_camera, m_waterSurfaces, frame);
}

void Engine::updateBenchmark(f64 realSeconds)
{
    // Each viewpoint for benchmarkFrames frames; the first 10 % (at most 30) warm up and are not
    // measured. `realSeconds` is the duration of the previous frame, so the first frame of a
    // viewpoint (which measures the old one) is skipped too.
    if (m_viewpoints.empty())
    {
        m_viewpoints.push_back({m_camera.transform.position, m_flyCamera.yaw(), m_flyCamera.pitch()});
    }
    const u64 perView = std::max<u64>(m_config.benchmarkFrames, 2);
    const u64 warmup = std::min<u64>(perView / 10, 30);
    const u64 view = m_benchmarkFrame / perView;
    const u64 frameInView = m_benchmarkFrame % perView;
    ++m_benchmarkFrame;
    if (view >= m_viewpoints.size())
    {
        if (!m_quitRequested)
        {
            for (const FrameTimeSummary& s : m_benchmarkResults)
            {
                const auto v = static_cast<usize>(&s - m_benchmarkResults.data());
                const render::FrameStats& stats = m_benchmarkStats[v];
                const render::BatchStats& batch = m_benchmarkBatches[v];
                G7_LOG_INFO(
                    "engine",
                    "benchmark viewpoint {}: {}; {} draws, {} buffer binds, {} pipeline changes, {}k tris; "
                    "main pass: {} batches ({} submeshes, {} commands), {} single draws, {} terrain chunks; "
                    "LOD {}/{}/{}",
                    v, s.toString(), stats.drawCalls, stats.bufferBinds, stats.pipelineChanges,
                    stats.triangles / 1000, batch.groups, batch.batchedDraws, batch.commands,
                    batch.singleDraws, m_benchmarkTerrainChunks[v], m_benchmarkLods[v][0],
                    m_benchmarkLods[v][1], m_benchmarkLods[v][2]);
            }
            const auto [worstAverage, worstP99] = std::accumulate(
                m_benchmarkResults.begin(), m_benchmarkResults.end(), std::pair{0.0, 0.0},
                [](auto acc, const auto& s)
                { return std::pair{std::max(acc.first, s.averageMs), std::max(acc.second, s.p99Ms)}; });
            G7_LOG_INFO("engine",
                        "benchmark on {}: slowest viewpoint {:.2f} ms avg ({:.0f} fps), p99 {:.2f} ms",
                        m_device ? m_device->info().renderer : "no device", worstAverage,
                        worstAverage > 0.0 ? 1000.0 / worstAverage : 0.0, worstP99);
            requestQuit();
        }
        return;
    }
    if (frameInView == 0)
    {
        setViewpoint(m_viewpoints[view]);
        m_benchmarkTimes.clear();
    }
    else if (frameInView > warmup)
    {
        m_benchmarkTimes.add(realSeconds);
    }
    if (frameInView + 1 == perView)
    {
        m_benchmarkResults.push_back(m_benchmarkTimes.summary());
        m_benchmarkStats.push_back(m_device ? m_device->stats() : render::FrameStats{});
        m_benchmarkBatches.push_back(m_meshRenderer.lastBatch());
        m_benchmarkTerrainChunks.push_back(m_hasTerrain ? m_terrain.drawnChunks() : 0);
        m_benchmarkLods.push_back(m_lodCounts);
        std::string passes;
        for (const render::PassTime& pass : m_passTimes.times())
        {
            passes += std::format("{}{} {:.2f} ms", passes.empty() ? "" : ", ", pass.name, pass.milliseconds);
        }
        G7_LOG_INFO("benchmark", "viewpoint {}: GPU passes: {}", m_benchmarkResults.size() - 1, passes);
    }
}

void Engine::saveScreenshot(u32 width, u32 height, const fs::Path& file)
{
    // The window's back buffer before the swap: RGBA, bottom row first.
    std::vector<u8> pixels = m_device->readPixels(0, 0, static_cast<i32>(width), static_cast<i32>(height));
    asset::ImageData image{width, height, {}};
    image.rgba8.resize(pixels.size());
    const usize row = static_cast<usize>(width) * 4;
    for (u32 y = 0; y < height; ++y)
    {
        std::copy_n(pixels.data() + (height - 1 - y) * row, row, image.rgba8.data() + y * row);
    }
    for (usize i = 3; i < image.rgba8.size(); i += 4)
    {
        image.rgba8[i] = 255; // the window's alpha is meaningless
    }
    if (auto saved = asset::savePng(file, image); !saved)
    {
        G7_LOG_ERROR("engine", "screenshot: {}", saved.error().message);
        return;
    }
    G7_LOG_INFO("engine", "screenshot saved to {}", fs::toUtf8(file));
}

void Engine::setTimeScale(f64 scale) noexcept
{
    m_timeScale = std::clamp(scale, 0.0, kMaxTimeScale);
}

void Engine::setPaused(bool paused) noexcept
{
    if (paused != m_paused)
    {
        m_paused = paused;
        G7_LOG_INFO("engine", "{}", paused ? "paused" : "resumed");
    }
}

void Engine::setDebugUiVisible(bool visible) noexcept
{
    if (visible != m_debugUiVisible)
    {
        m_debugUiVisible = visible;
        G7_LOG_INFO("engine", "debug UI {}", visible ? "on" : "off");
    }
}

void Engine::runDebugUi(f64 realSeconds)
{
    // ImGui is only the debug and editor UI (ADR 0009): the game itself is the game UI's (M14).
    m_debugUiFrame = (m_debugUiVisible || m_consoleOpen) && m_debugUi.valid();
    m_window->setTextInput(m_debugUiFrame && m_debugUi.wantsText());
    if (!m_debugUiFrame)
    {
        return;
    }
    const auto size = m_window->size();
    const auto pixels = m_window->pixelSize();
    m_debugUi.beginFrame(m_input, Vec2(static_cast<f32>(size.width), static_cast<f32>(size.height)),
                         Vec2(static_cast<f32>(pixels.width), static_cast<f32>(pixels.height)),
                         static_cast<f32>(realSeconds));

    if (m_consoleOpen)
    {
        consoleUi(); // also without the other debug windows
    }
    if (!m_debugUiVisible)
    {
        return;
    }
    // Statistics are from the previous frame (this one is not rendered yet).
    ui::EnginePanel panel;
    panel.frame = m_device->stats();
    panel.cameraPosition = m_camera.transform.position;
    panel.width = pixels.width;
    panel.height = pixels.height;
    panel.simulationTicks = m_simTicks;
    panel.fovDegrees = toDegrees(m_camera.fovY);
    panel.flySpeed = m_flyCamera.speed;
    panel.tonemapper = m_postSettings.tonemapper;
    panel.exposure = m_postSettings.exposure;
    panel.fogStart = m_environment.fogStart;
    panel.fogDensity = m_fogBaseDensity;
    panel.sun = m_sunEnabled;
    panel.hour = m_gameTime.hourOfDay();
    panel.minuteSeconds = static_cast<f32>(m_gameTime.secondsPerMinute());
    const f32 shownHour = panel.hour;
    panel.shadowDebug = m_shadowDebug;
    panel.lod = m_lodSettings.forced;
    panel.lodCounts = m_lodCounts;
    panel.debugDraw = m_debugOverlay;
    panel.paused = m_paused;
    panel.timeScale = static_cast<f32>(m_timeScale);
    for (const render::PassTime& pass : m_passTimes.times())
    {
        panel.passTimes.emplace_back(pass.name, pass.milliseconds);
    }
    m_debugUi.enginePanel(panel);
    playerAnimationUi();
    creaturesUi();
    aiUi();
    grassUi(); // M17 G3
    for (EngineTool* tool : m_tools)
    {
        tool->ui(*this, m_debugUi);
    }

    m_camera.fovY = toRadians(panel.fovDegrees);
    m_flyCamera.speed = panel.flySpeed;
    m_postSettings.tonemapper = panel.tonemapper;
    m_postSettings.exposure = panel.exposure;
    m_environment.fogStart = panel.fogStart;
    m_fogStart = panel.fogStart;
    m_fogBaseDensity = panel.fogDensity;
    m_sunEnabled = panel.sun;
    if (panel.hour != shownHour)
    {
        const auto minutes = static_cast<u32>(panel.hour * 60.0f);
        m_gameTime.setTime(m_gameTime.day(), minutes / 60 % 24, minutes % 60);
    }
    m_gameTime.setSecondsPerMinute(panel.minuteSeconds);
    m_shadowDebug = panel.shadowDebug;
    setForcedLod(panel.lod);
    setDebugOverlay(panel.debugDraw);
    setPaused(panel.paused);
    setTimeScale(panel.timeScale);
}

void Engine::setDebugOverlay(bool enabled) noexcept
{
    if (enabled != m_debugOverlay)
    {
        m_debugOverlay = enabled;
        G7_LOG_INFO("engine", "debug overlay {}", enabled ? "on" : "off");
    }
}

void Engine::addDebugOverlay(u32 width, u32 height)
{
    // Frame statistics in the top-left corner (until the ImGui overlay exists).
    const render::FrameStats& stats = m_device->stats();
    const f64 ms = m_smoothedFrameSeconds * 1000.0;
    const Vec3& p = m_camera.transform.position;
    render::FreeFlyCamera look; // the camera's yaw and pitch, as --yaw/--pitch take them
    look.attach(m_camera);
    m_debugDraw.screenText(Vec2(8.0f, 8.0f),
                           std::format("{:.0f} fps  {:.2f} ms{}\n{} draws  {} binds  {:.1f}k tris  {}/{} "
                                       "objects (hidden: {} far, {} small)\n{}x{}  cam {:.1f} {:.1f} {:.1f}  "
                                       "yaw {:.0f} pitch {:.0f}  day {} {:02}:{:02}",
                                       ms > 0.0 ? 1000.0 / ms : 0.0, ms, m_paused ? "  PAUSED" : "",
                                       stats.drawCalls, stats.bufferBinds, stats.triangles / 1000.0,
                                       m_visibleInstances, m_instances.size(), m_culledFar, m_culledSmall,
                                       width, height, p.x, p.y, p.z, glm::degrees(look.yaw()),
                                       glm::degrees(look.pitch()), m_gameTime.day(),
                                       static_cast<u32>(m_gameTime.minuteOfDay()) / 60,
                                       static_cast<u32>(m_gameTime.minuteOfDay()) % 60),
                           Vec4(1.0f), 2.0f);

    // World origin and the scene: ground grid, bounds (with the name for a single model), torches.
    m_debugDraw.axes(Mat4(1.0f), 1.0f);
    addWorldDebugOverlay();
    if (m_sceneBounds.max.x < m_sceneBounds.min.x)
    {
        return;
    }
    const AABB& bounds = m_sceneBounds;
    const f32 size = std::max(glm::length(bounds.max - bounds.min), 1.0f);
    const f32 spacing = std::exp2(std::round(std::log2(size / 8.0f))); // ~8 cells across the scene
    m_debugDraw.grid(Vec3(0.0f, bounds.min.y, 0.0f), spacing * 40.0f, spacing,
                     {Vec4(0.6f, 0.6f, 0.6f, 0.35f)});
    const Vec4 yellow(1.0f, 0.85f, 0.2f, 1.0f);
    if (m_config.scene.empty())
    {
        m_debugDraw.box(bounds, {yellow});
        m_debugDraw.text(Vec3(bounds.center().x, bounds.max.y, bounds.center().z) +
                             Vec3(0.0f, size * 0.08f, 0.0f),
                         m_sceneName, {yellow}, 2.0f);
    }
    else
    {
        const Frustum view = m_camera.frustum();
        for (const SceneInstance& instance : m_instances)
        {
            if (instance.model != m_groundModel.get() && view.intersects(instance.bounds))
            {
                m_debugDraw.box(instance.bounds, {Vec4(1.0f, 0.85f, 0.2f, 0.25f)});
            }
        }
    }
    for (const render::PointLight& light : m_lights)
    {
        const render::DebugStyle style{Vec4(1.0f, 0.55f, 0.2f, 0.8f)};
        m_debugDraw.cross(light.position, std::min(size * 0.05f, 0.5f), style);
        m_debugDraw.sphere(light.position, light.radius, style);
    }
}

void Engine::addWorldDebugOverlay()
{
    drawPlayerDebug();
    // Vobs that draw nothing themselves: start points, triggers, sounds; mobs get their definition.
    const Vec4 green(0.3f, 1.0f, 0.4f, 1.0f);
    m_scene.each<world::Vob, world::StartPoint, world::WorldTransform>(
        [&](entt::entity, const world::Vob& vob, const world::StartPoint&, const world::WorldTransform& t)
        {
            const Vec3 feet(t.matrix[3]);
            const Vec3 forward = glm::normalize(Vec3(t.matrix * Vec4(0.0f, 0.0f, -1.0f, 0.0f)));
            m_debugDraw.cross(feet, 0.3f, {green});
            m_debugDraw.line(feet, feet + Vec3(0.0f, world::kStartEyeHeight, 0.0f), {green});
            m_debugDraw.arrow(feet + Vec3(0.0f, world::kStartEyeHeight, 0.0f),
                              feet + Vec3(0.0f, world::kStartEyeHeight, 0.0f) + forward, {green});
            m_debugDraw.text(feet + Vec3(0.0f, world::kStartEyeHeight + 0.4f, 0.0f), vob.nameText, {green});
        });
    m_scene.each<world::Vob, world::TriggerVolume, world::WorldTransform>(
        [&](entt::entity, const world::Vob& vob, const world::TriggerVolume& volume,
            const world::WorldTransform& t)
        {
            const bool inside = m_triggers.isInside(vob.id, kCameraProbe);
            const render::DebugStyle style{inside ? Vec4(1.0f, 0.3f, 0.3f, 1.0f)
                                                  : Vec4(0.4f, 0.7f, 1.0f, 0.8f)};
            if (volume.shape == world::TriggerVolume::Shape::Box)
            {
                m_debugDraw.box(t.matrix, volume.halfExtents, style);
            }
            else
            {
                const f32 scale = std::max({glm::length(Vec3(t.matrix[0])), glm::length(Vec3(t.matrix[1])),
                                            glm::length(Vec3(t.matrix[2]))});
                m_debugDraw.sphere(Vec3(t.matrix[3]), volume.radius * scale, style);
            }
            m_debugDraw.text(Vec3(t.matrix[3]), vob.nameText, style);
        });
    m_scene.each<world::Vob, world::SoundEmitter, world::WorldTransform>(
        [&](entt::entity, const world::Vob&, const world::SoundEmitter& sound, const world::WorldTransform& t)
        {
            const render::DebugStyle style{Vec4(0.8f, 0.5f, 1.0f, 0.6f)};
            m_debugDraw.cross(Vec3(t.matrix[3]), 0.3f, style);
            m_debugDraw.circle(Vec3(t.matrix[3]), Vec3(0.0f, 1.0f, 0.0f), sound.range, style);
            m_debugDraw.text(Vec3(t.matrix[3]) + Vec3(0.0f, 0.4f, 0.0f), sound.sound, style);
        });
    // Levels of detail: models that have some, coloured by the level drawn (green full, yellow lod1, red
    // lod2).
    const f32 lodReach = m_lodSettings.lod2Distance * 2.0f;
    for (const SceneInstance& instance : m_instances)
    {
        if (instance.model->mesh.maxLod() == 0 ||
            glm::length(instance.bounds.center() - m_camera.transform.position) > lodReach)
        {
            continue;
        }
        const Vec4 colours[] = {Vec4(0.3f, 1.0f, 0.3f, 0.7f), Vec4(1.0f, 0.9f, 0.2f, 0.7f),
                                Vec4(1.0f, 0.3f, 0.2f, 0.7f)};
        m_debugDraw.box(instance.bounds, render::DebugStyle{colours[std::min<u32>(instance.lod, 2)]});
    }
    drawWaynet();     // M9: way points, edges, freepoints, the routes NPCs walk
    drawAiSenses();   // M9: the senses of the NPC selected in the window "AI"
    drawGrassTiles(); // M17 G3: the grass tiles (window "Grass")
    m_scene.each<world::Vob, world::MobRef, world::WorldTransform>(
        [&](entt::entity, const world::Vob&, const world::MobRef& mob, const world::WorldTransform& t)
        {
            const render::DebugStyle style{Vec4(1.0f, 0.85f, 0.2f, 1.0f)};
            m_debugDraw.cross(Vec3(t.matrix[3]) + Vec3(0.0f, 1.0f, 0.0f), 0.2f, style); // focus point (M8)
            m_debugDraw.text(Vec3(t.matrix[3]) + Vec3(0.0f, 1.3f, 0.0f), mob.definition, style);
        });
}

void Engine::shutdown()
{
    if (!m_initialized)
    {
        return;
    }
    // Shutdown in reverse init order.
    G7_LOG_INFO("engine", "shutdown");
    m_debugUi = {}; // releases its GL textures
    m_debugRenderer = {};
    m_particleRenderer.reset();
    m_debugDraw.clear();
    m_terrain = {};
    m_meshRenderer = {};
    m_post = {};
    m_sceneTarget = {};
    m_shadowMap = {};
    m_instances.clear();
    m_groundModel.reset();
    m_waterRenderer = {};
    m_ssao = {};
    m_probes = {};
    m_screenHistory = {};
    m_worldItems.clear();
    m_itemModels.clear();
    m_scriptModels.clear();
    m_scripts.reset();
    m_creatures.clear();
    m_figure.reset();
    m_models.clear();
    m_geometry.reset(); // after every mesh that lives in it
    m_assets.reset();   // before the VFS (a member destroyed after it)
    m_backgroundPipeline = {};
    m_backgroundProgram = nullptr;
    m_shaders.reset();
    m_device.reset(); // GL objects need the context
    m_glContext.reset();
    m_window.reset();
    m_initialized = false;
}
} // namespace g7

namespace g7
{
void Engine::addLoadPhase(std::string name, f64 startSeconds)
{
    const f64 now = platform::nowSeconds();
    LoadPhase phase{std::move(name), (now - startSeconds) * 1000.0, (now - m_startSeconds) * 1000.0};
    G7_LOG_DEBUG("engine", "load phase {}: {:.0f} ms (at {:.0f} ms)", phase.name, phase.ms, phase.endMs);
    m_loadPhases.push_back(std::move(phase));
}

void Engine::addFigureLoadPhases()
{
    // Inside "figures and clips": where the time of the figures built by world_loaded went (plan M17 cooked
    // figures, part A). Wall clock, summed over the figures; "other" is graphs, skeletons and animators.
    const FigureLoadTimes& t = m_figureLoadTimes;
    if (t.figures == 0)
    {
        return;
    }
    const f64 endMs = m_loadPhases.empty() ? 0.0 : m_loadPhases.back().endMs;
    const f64 other = t.total - t.parts - t.sets - t.assemble - t.images - t.upload;
    const std::pair<const char*, f64> parts[] = {
        {"figures: parts", t.parts},   {"figures: clip sets", t.sets},    {"figures: assemble", t.assemble},
        {"figures: images", t.images}, {"figures: GPU upload", t.upload}, {"figures: other", other}};
    for (const auto& [name, ms] : parts)
    {
        m_loadPhases.push_back({name, ms, endMs});
    }
    G7_LOG_INFO(
        "engine",
        "figures: {} built in {:.0f} ms - parts {:.0f}, clip sets {:.0f}, assemble {:.0f}, images {:.0f}, "
        "upload {:.0f}, other {:.0f}",
        t.figures, t.total, t.parts, t.sets, t.assemble, t.images, t.upload, other);
}

render::FrameStats Engine::frameStats() const noexcept
{
    return m_device ? m_device->stats() : render::FrameStats{};
}
} // namespace g7

namespace g7
{
std::string Engine::rendererName() const
{
    return m_device ? m_device->info().renderer : std::string("no device");
}
} // namespace g7

namespace g7
{
bool Engine::setWeatherSettled(std::string_view name, bool lock)
{
    if (!m_weather.set(name, m_gameTime.clock(), 0.0))
    {
        return false;
    }
    m_weather.settle();
    m_weather.lock(lock);
    return true;
}
} // namespace g7
