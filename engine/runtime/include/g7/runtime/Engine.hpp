#pragma once

// Module: g7::runtime
// Verbindet alle Engine-Module zu einer lauffaehigen Anwendung: Initialisierungsreihenfolge,
// Hauptschleife (fester Simulationsschritt + interpoliertes Rendern), Shutdown.
// Spezifikation: docs/02-architecture.md ("Hauptschleife", "Initialisierung")

#include <g7/ai/Waynet.hpp>
#include <g7/asset/AssetManager.hpp>
#include <g7/asset/FigureAssembly.hpp>
#include <g7/asset/ImageData.hpp>
#include <g7/asset/MeshData.hpp>
#include <g7/asset/ScriptTexts.hpp>
#include <g7/asset/TextureData.hpp>
#include <g7/asset/Vfs.hpp>
#include <g7/asset/VoiceLines.hpp>
#include <g7/audio/Audio.hpp>
#include <g7/audio/Music.hpp>
#include <g7/core/Clock.hpp>
#include <g7/core/Config.hpp>
#include <g7/core/Jobs.hpp>
#include <g7/core/Result.hpp>
#include <g7/core/Types.hpp>
#include <g7/gameplay/Character.hpp>
#include <g7/gameplay/Combat.hpp>
#include <g7/gameplay/Focus.hpp>
#include <g7/gameplay/Magic.hpp>
#include <g7/gameplay/Mobs.hpp>
#include <g7/gameplay/Movement.hpp>
#include <g7/gameplay/Telekinesis.hpp>
#include <g7/gameplay/WeaponSweep.hpp>
#include <g7/physics/Character.hpp>
#include <g7/physics/Physics.hpp>
#include <g7/platform/Actions.hpp>
#include <g7/platform/GlContext.hpp>
#include <g7/platform/Input.hpp>
#include <g7/platform/Window.hpp>
#include <g7/render/Bloom.hpp>
#include <g7/render/Camera.hpp>
#include <g7/render/DebugDraw.hpp>
#include <g7/render/Device.hpp>
#include <g7/render/Grass.hpp>
#include <g7/render/Material.hpp>
#include <g7/render/Mesh.hpp>
#include <g7/render/Particles.hpp>
#include <g7/render/PassTimes.hpp>
#include <g7/render/PostProcess.hpp>
#include <g7/render/Rain.hpp>
#include <g7/render/ReflectionProbes.hpp>
#include <g7/render/ScreenHistory.hpp>
#include <g7/render/ShaderLibrary.hpp>
#include <g7/render/SpellFx.hpp>
#include <g7/render/Ssao.hpp>
#include <g7/render/Terrain.hpp>
#include <g7/render/Visibility.hpp>
#include <g7/render/Water.hpp>
#include <g7/runtime/EngineTool.hpp>
#include <g7/runtime/FrameTimes.hpp>
#include <g7/runtime/MenuFlight.hpp>
#include <g7/runtime/SceneFile.hpp>
#include <g7/runtime/StartView.hpp>
#include <g7/save/GameState.hpp>
#include <g7/save/SaveFile.hpp>
#include <g7/script/ScriptVm.hpp>
#include <g7/ui/Canvas.hpp>
#include <g7/ui/DebugUi.hpp>
#include <g7/ui/Hud.hpp>
#include <g7/ui/ItemCell.hpp>
#include <g7/ui/ItemPreview.hpp>
#include <g7/ui/ItemScreen.hpp>
#include <g7/ui/JournalScreens.hpp>
#include <g7/ui/MenuScreens.hpp>
#include <g7/ui/Navigation.hpp>
#include <g7/ui/Screen.hpp>
#include <g7/ui/Strings.hpp>
#include <g7/ui/UiResources.hpp>
#include <g7/world/DayCycle.hpp>
#include <g7/world/EventNet.hpp>
#include <g7/world/GameTime.hpp>
#include <g7/world/Movers.hpp>
#include <g7/world/Scene.hpp>
#include <g7/world/Terrain.hpp>
#include <g7/world/Triggers.hpp>
#include <g7/world/Water.hpp>
#include <g7/world/Weather.hpp>
#include <g7/world/WorldFile.hpp>

#include <deque>
#include <functional>
#include <map>
#include <memory>
#include <optional>
#include <random>
#include <set>
#include <span>
#include <string>
#include <unordered_map>
#include <vector>

namespace g7
{
/// A model on the GPU, shared by all its instances, with the asset handles it was built from.
struct LoadedModel
{
    render::Mesh mesh;
    render::MaterialSet materials;
    std::string name; ///< VFS path
    AABB bounds;      ///< model space, from the CPU data (also without a GPU: --no-render)
    asset::Handle<asset::MeshData> source;
    std::vector<asset::Handle<asset::TextureData>> images; ///< parallel to MeshData::images (external ones)
    u32 sourceVersion = 0; ///< versions uploaded to the GPU (hot reload compares them)
    std::vector<u32> imageVersions;
};

/// A Lua `Mob` definition (gameplay.md "Mob-Interaktion") as plain values, for the editor.
struct MobDefinitionInfo
{
    std::string definition;                            ///< instance name ("mob_camp_chest")
    std::string name;                                  ///< focus name
    std::string type;                                  ///< mob type of data/mobs.toml
    std::string owner;                                 ///< Npc instance or guild; empty: nobody's
    std::string lock;                                  ///< combination ("LRRL"); empty: open
    std::string key;                                   ///< item instance that unlocks it
    std::vector<std::pair<std::string, u32>> contents; ///< items and counts
};

/// One entry of a Lua `Routine` (ai.md "Tagesabläufe"): the window [from, to), across midnight when to <=
/// from.
struct RoutineEntryInfo
{
    std::string from; ///< "06:00" as written
    std::string to;
    std::string state; ///< "zs_sweep"
    std::string at;    ///< way point or freepoint
    friend bool operator==(const RoutineEntryInfo&, const RoutineEntryInfo&) = default;
};

/// A Lua `Routine` instance as plain values (editor, M16 part E).
struct RoutineInfo
{
    std::string name; ///< "rtn_farmer_woman"
    std::string file; ///< the script it is written in ("routines/camp.lua")
    std::vector<RoutineEntryInfo> entries;
    friend bool operator==(const RoutineInfo&, const RoutineInfo&) = default;
};

/// An NPC of the world with its routine (editor ghosts).
struct NpcRoutineInfo
{
    u32 creature = 0;
    std::string npc;     ///< the Npc instance
    std::string routine; ///< empty: none
    Vec3 position{0.0f};
};

/// One placed model with its world bounds (for culling).
struct SceneInstance
{
    const LoadedModel* model = nullptr;
    Mat4 transform{1.0f};
    AABB bounds;
    bool sizeCullable = true; ///< deco: may vanish when small on screen (render.md "Sichtbarkeit")
    world::VobId vob;         ///< the mesh vob drawn (0: ground plate, --view-mesh, test scenes)
    bool solid = true;        ///< collides and casts shadows (false: the water surface placeholder)
    u32 lod = 0;              ///< level of detail drawn now (chosen by distance with hysteresis)
    /// Furniture of rooms (render.md "Innenräume"): the indoor boxes wholly holding it, a range of
    /// Engine::m_instanceRooms (count 0: not inside a room).
    u32 roomFirst = 0;
    u32 roomCount = 0;
};

/// A landing of the player: fall height from the highest point and the hit points it cost.
/// An item lying in the world (M8), as the engine reports it.
struct WorldItemInfo
{
    world::VobId vob;
    std::string instance;
    u32 count = 1;
    Vec3 position{0.0f};
};

/// What the hero has in focus (M8): kind, id (VobId value for items and mobs, creature id for NPCs) and its
/// name.
struct FocusInfo
{
    gameplay::FocusKind kind = gameplay::FocusKind::Item;
    u64 id = 0;
    std::string name;
};

/// A mob vob as the engine reports it (M8 part C): its Lua definition, type, focus name, lock and contents.
struct MobInfo
{
    std::string definition;
    std::string type;
    std::string name;
    bool locked = false;
    bool open = false; ///< chest lid up, door open
    std::vector<gameplay::ItemStack> contents;
    Vec3 position{0.0f}; ///< of the vob in the world
};

/// A moving part of the world (dungeon D2: gate, secret wall, trapdoor), as the engine reports it.
struct MoverInfo
{
    std::string name;
    world::Mover::Kind kind = world::Mover::Kind::Gate;
    bool open = false;   ///< where it goes (or stands): open
    f32 position = 0.0f; ///< 0 closed .. 1 open
    bool moving = false;
    bool blocks = false; ///< closes the waynet edges through it now
    u32 crushes = 0;     ///< times it stopped on someone in its way
};

/// What the hero does at a mob (keys, or the lockpick window's buttons).
enum class MobCommand : u8
{
    Leave,    ///< stop using it (the leave clip plays)
    TurnLeft, ///< lockpicking
    TurnRight,
};

struct PlayerLanding
{
    f32 height = 0.0f;
    f32 damage = 0.0f;
    bool intoWater = false;
    Vec3 feet{0.0f};
    u64 tick = 0; ///< simulation tick of the landing
};

namespace animation
{
class Animator;
struct AnimGraph;
class FaceAnimator;
} // namespace animation
namespace script
{
class ScriptVm;
class Value;
struct Instance;
} // namespace script
struct AnimatedFigure; // animated figures (EngineFigure.cpp)
struct PlayerFigure;   // the animated hero
struct Creature;       // an animal (EngineCreatures.cpp)

/// The socket the hero holds a rune or scroll in: the left hand, the casting hand of the mag clips (M17,
/// figuren #409; contract in animation.md).
inline constexpr std::string_view kMagicSocket = "socket_hand_l";
/// Where the rune sits in kMagicSocket: between the fingertips of the grip pose mag/s_grip (figuren #425,
/// animation-list.md "Griff"), metres in the socket's space; after it half a turn about the rune's long axis
/// (+Y) turns its sign away from the palm.
inline constexpr Vec3 kRuneGripOffset{-0.0935f, 0.0155f, -0.052f};
/// translate(kRuneGripOffset) * rotateY(pi): the rune's transform in kMagicSocket.
[[nodiscard]] Mat4 runeGripTransform() noexcept;

struct EngineConfig
{
    std::string appName = "Gothar";
    /// Seeds the engine's random numbers and Lua's math.random (tests: the same run every time); unset:
    /// random.
    std::optional<u32> randomSeed;
    f64 simulationHz = 60.0; ///< Fixed simulation rate.
    u64 maxFrames = 0;       ///< 0 = unlimited. Used by tests and headless runs.
    f64 maxFps = 0.0;        ///< Frame-rate cap with a window; 0 = unlimited. Headless is never capped.
    /// > 0: every frame advances exactly this much time instead of real time (deterministic
    /// tests and CI runs).
    f64 fixedFrameSeconds = 0.0;
    bool headless = false; ///< No window (tests, CI smoke test).
    bool render = true;    ///< OpenGL rendering in the window (false: window without GL, --no-render).
    /// Engine shaders; empty = gamePath("shaders"). Point it at engine/render/shaders to edit the
    /// sources live with hot-reload ([render] shader_dir).
    fs::Path shaderDirectory;
    /// Optional model shown at the origin (--view-mesh, glTF or .g7mesh); the debug camera frames it.
    /// A VFS path, or a file on disk whose folder is then mounted under "local/".
    fs::Path viewMesh;
    bool sun = true; ///< false: no sunlight (--no-sun), to judge point lights alone.
    /// Optional test scene (--scene, format in SceneFile.hpp); replaces --view-mesh. VFS path or file
    /// on disk like viewMesh.
    fs::Path scene;
    /// Optional world (--world, .g7world); VFS path or file on disk like viewMesh. Takes precedence
    /// over scene and viewMesh.
    fs::Path world;
    /// After loading, write the scene's world vobs as .g7world to this file (--save-world).
    fs::Path saveWorld;
    u32 viewpoint = 0; ///< Start viewpoint of the scene (--viewpoint=N).
    /// Start point of the world by name (--start); empty = the one with the lowest id.
    std::string start;
    /// Game time at start, "HH:MM" (--time); empty = [time] start (default 08:00).
    std::string startTime;
    /// Weather state at start (--weather, M17 E1); empty = data/weather.toml's start and schedule.
    std::string weather;
    /// Console lines (Lua) run once after start (--exec, repeatable), e.g. `insert_npc('npc_farmer_woman')`.
    std::vector<std::string> exec;
    /// --cam, --yaw, --pitch, --fly, --player: a view to reproduce (StartView.hpp), applied after loading.
    StartView view;
    bool ground = true; ///< Ground plate under the --view-mesh model (--no-ground).
    /// Player figure at the start point of a loaded world (M5); off in the editor (--editor) and with
    /// --benchmark, which drive the camera themselves.
    bool player = true;
    /// Benchmark (--benchmark): visits the scene's viewpoints for `benchmarkFrames` frames each, logs
    /// frame-time statistics and quits. The caller turns VSync and the frame cap off.
    bool benchmark = false;
    u32 benchmarkFrames = 300;
    /// Level of detail for every static model (--lod=0|1|2, test images); -1 = by distance (--lod=auto).
    i32 forcedLod = -1;
    /// The game UI's sample page over the scene (--ui-sample, M14 part A): every text role, frame and bar.
    bool uiSample = false;
    /// Where the save slots are (M15 part D); empty: the user directory's "saves".
    fs::Path saveDirectory;
    /// Where the crash reports are (release.md part B; main installs the handler): the main menu points out
    /// new ones once. Empty: not looked at (tests).
    fs::Path crashDirectory;
    /// A folder of scripts over the game's (VFS "scripts/", above the repository's): files the editor writes
    /// go there (M16 part E; tests). Empty: the editor writes into the scripts folder on disk.
    fs::Path extraScriptDirectory;
    /// Saves the last rendered frame as PNG (--screenshot=<file>), e.g. with --frames or --benchmark.
    fs::Path screenshot;
    platform::WindowDesc window; ///< Used unless headless.
    /// Start in the main menu (M14 part F): the menu world ([menu] world) with the camera flight and no
    /// player; New Game loads [game] world at [game] start. Set by the game when no world, scene or model is
    /// given.
    bool mainMenu = false;
    /// The user config the options are saved to (only what differs from `defaultSettings`); empty: not saved.
    fs::Path userConfig;
    /// The shipped defaults (engine.toml) without the user config, to tell what the player changed.
    Config defaultSettings;
    /// Merged settings (engine.toml + user config). The engine reads [input] (scheme,
    /// stick_deadzone) and [bindings.<scheme>]; window settings are applied by the caller.
    Config settings;
};

class Engine
{
public:
    explicit Engine(EngineConfig config);
    ~Engine();

    Engine(const Engine&) = delete;
    Engine& operator=(const Engine&) = delete;

    /// Initializes all subsystems in dependency order.
    [[nodiscard]] Result<void> init();

    /// Runs the main loop until quit is requested or maxFrames is reached.
    /// Returns the process exit code.
    int run();
    /// Runs a single frame (events, simulation steps, render, frame cap). Returns false once
    /// quitting was requested. run() is a loop over this; tests use it to step frame by frame.
    [[nodiscard]] bool runFrame();

    void requestQuit() noexcept { m_quitRequested = true; }

    [[nodiscard]] u64 frameCount() const noexcept { return m_frameCount; }
    /// The merged settings as they are now (options change them, M14 part F).
    [[nodiscard]] const Config& settings() const noexcept { return m_config.settings; }
    /// GPU time per render pass, smoothed (M17; empty without a renderer).
    [[nodiscard]] const std::vector<render::PassTime>& passTimes() const noexcept
    {
        return m_passTimes.times();
    }
    /// Draw calls, triangles and so on of the last frame (M17 perf; zero without a renderer).
    [[nodiscard]] render::FrameStats frameStats() const noexcept;
    /// The GPU (GL renderer string), or "no device".
    [[nodiscard]] std::string rendererName() const;
    /// Load times since start (M17 perf, part B): assets, scripts, world, houses, figures and clips, first
    /// frame, models settled; in the order they happened.
    [[nodiscard]] const std::vector<LoadPhase>& loadPhases() const noexcept { return m_loadPhases; }
    /// Puts camera and player as the start options would (--cam/--yaw/--pitch/--player/--fly; perf runs).
    void applyView(const StartView& view);
    /// The free camera at `position`, turned to yaw/pitch (degrees, as --yaw/--pitch), quietly (no log line);
    /// with a player in fly mode so the player camera does not take over. For tools moving the view every
    /// frame (perf paths, MD0).
    void placeFreeCamera(const Vec3& position, f32 yawDegrees, f32 pitchDegrees);
    /// Spawns the script Npc instance `name` (like the scripts do; perf stress runs, tests). Returns its id.
    [[nodiscard]] Result<u32> spawnScriptNpc(std::string_view name, const Vec3& at, f32 yaw)
    {
        return spawnNpc(name, at, yaw);
    }
    /// The bloom of the last frame (M17 P1): settings from the time of day and [render] bloom.
    [[nodiscard]] const render::BloomSettings& bloomSettings() const noexcept { return m_bloomSettings; }
    /// The colour grading of the last frame (M17 P2), after the zone fade.
    [[nodiscard]] const render::Grading& grading() const noexcept { return m_grading; }
    /// Water (M17 W1): the surfaces, how many were drawn last frame, the quality.
    [[nodiscard]] std::span<const render::WaterSurface> waterSurfaces() const noexcept
    {
        return m_waterSurfaces;
    }
    [[nodiscard]] u32 waterSurfacesDrawn() const noexcept { return m_waterDrawn; }
    [[nodiscard]] render::WaterQuality waterQuality() const noexcept { return m_waterQuality; }
    /// Ambient occlusion with depth prepass (M17 P3, [render] ssao) and whether it was drawn last frame.
    [[nodiscard]] bool ssaoEnabled() const noexcept { return m_ssaoEnabled; }
    [[nodiscard]] const render::Ssao& ssao() const noexcept { return m_ssao; }
    [[nodiscard]] const render::WaterStyles& waterStyles() const noexcept { return m_waterStyles; }
    /// The water body the camera is under the surface of (M17 W3); nullptr above water.
    [[nodiscard]] const world::WaterBody* cameraWater() const noexcept;
    /// The post settings of the last frame (bloom, grading, under water).
    [[nodiscard]] const render::PostSettings& postSettings() const noexcept { return m_postSettings; }
    /// The grading for a point: the time of day overridden by the zones there (music, ambient, indoor).
    [[nodiscard]] render::Grading gradingAt(const render::Grading& timeOfDay, const Vec3& point) const;

    // Save games (M15, EngineSave.cpp, docs/modules/save.md)
    /// The game as it is now: time, Story, named timers, the hero and the current world (its delta against
    /// the file, dropped items, mobs, NPCs, spent triggers). Errors: no world, a function in Story.
    [[nodiscard]] Result<save::GameState> captureGame();
    /// Puts a captured game back: loads its world from the file with the delta (scripts hear
    /// world_loaded(world, true) and insert nobody), the saved NPCs and items, Story, timers, the hero.
    [[nodiscard]] Result<void> applyGame(const save::GameState& state);
    /// Shadow tiles drawn per cascade since start (far cascades less often than every frame).
    [[nodiscard]] const std::array<u32, 4>& cascadeDraws() const noexcept { return m_cascadeDraws; }
    [[nodiscard]] u64 simulationTicks() const noexcept { return m_simTicks; }
    /// Simulated time in seconds (ticks * step): stands still while paused, follows timeScale.
    [[nodiscard]] f64 simulationTime() const noexcept
    {
        return static_cast<f64>(m_simTicks) * m_fixedStep.step();
    }
    /// Interpolation factor between the last two simulation states, for rendering.
    [[nodiscard]] f64 frameAlpha() const noexcept { return m_fixedStep.alpha(); }

    /// Speed of simulated time relative to real time, clamped to [0, kMaxTimeScale].
    void setTimeScale(f64 scale) noexcept;
    [[nodiscard]] f64 timeScale() const noexcept { return m_timeScale; }
    /// Paused: events and rendering continue, the simulation does not advance and does not
    /// catch up afterwards.
    void setPaused(bool paused) noexcept;
    [[nodiscard]] bool paused() const noexcept { return m_paused; }
    /// Whether ImGui (debug and editor UI only, ADR 0009) began a frame in the last frame.
    [[nodiscard]] bool debugUiFrame() const noexcept { return m_debugUiFrame; }
    static constexpr f64 kMaxTimeScale = 10.0;

    /// Virtual file system with the mounts of [assets] (docs/modules/asset.md).
    [[nodiscard]] asset::Vfs& vfs() noexcept { return m_vfs; }
    /// Asset loading through the VFS; update() runs once per frame.
    [[nodiscard]] asset::AssetManager& assets() noexcept { return *m_assets; }
    /// A loaded model by its VFS path (as first requested), or nullptr.
    [[nodiscard]] const LoadedModel* model(std::string_view path) const;
    /// Render device, or nullptr without rendering.
    [[nodiscard]] render::Device* renderDevice() noexcept { return m_device.get(); }
    /// Placed objects of the scene (--scene / --view-mesh, ground included) and how many were drawn in
    /// the last frame after frustum culling.
    [[nodiscard]] usize sceneObjectCount() const noexcept { return m_instances.size(); }
    [[nodiscard]] u32 visibleSceneObjects() const noexcept { return m_visibleInstances; }
    /// Objects the last frame hid for their distance (view_distance) or size (size_cull) - counted among
    /// the objects of the grid cells it visited (whole cells beyond view_distance are skipped uncounted).
    [[nodiscard]] u32 culledByDistance() const noexcept { return m_culledFar; }
    /// Objects the last frame drew beyond view_distance for the far view (render.md "Fernsicht").
    [[nodiscard]] u32 farViewObjects() const noexcept { return m_culledFarView; }
    [[nodiscard]] u32 culledBySize() const noexcept { return m_culledSmall; }
    /// Objects wholly inside rooms the last frame left out of the main pass because the camera was in no room
    /// and farther than [render] indoor_cull_distance from theirs (render.md "Innenräume").
    [[nodiscard]] u32 culledIndoors() const noexcept { return m_culledIndoor; }
    /// The same for the shadow cascades of the last frame (summed over the cascades drawn).
    [[nodiscard]] u32 culledIndoorShadows() const noexcept { return m_culledIndoorShadow; }
    [[nodiscard]] const render::CullSettings& cullSettings() const noexcept { return m_cullSettings; }
    /// Multi-draw batches (engine.toml [render] multi_draw, default on); off draws every mesh on its own.
    void setMultiDraw(bool enabled) noexcept { m_multiDraw = enabled; }
    [[nodiscard]] bool multiDraw() const noexcept { return m_multiDraw; }
    /// Batches of the last main pass.
    [[nodiscard]] const render::BatchStats& lastBatch() const noexcept { return m_meshRenderer.lastBatch(); }
    render::CullSettings& cullSettings() noexcept { return m_cullSettings; }
    /// Terrain of the loaded world, or nullptr; chunks drawn in the last frame.
    [[nodiscard]] const world::Heightfield* terrain() const noexcept
    {
        return m_hasTerrain ? &m_heightfield : nullptr;
    }
    [[nodiscard]] u32 visibleTerrainChunks() const noexcept
    {
        return m_hasTerrain ? m_terrain.drawnChunks() : 0;
    }
    /// Vobs of the loaded world or scene.
    [[nodiscard]] world::Scene& scene() noexcept { return m_scene; }
    /// Camera used for rendering (a free-flying debug camera until the player exists, M5).
    [[nodiscard]] render::Camera& camera() noexcept { return m_camera; }
    /// Level change: between this frame and the next, the current world is kept as it is (for coming back)
    /// and `world` (VFS path of a .g7world) is loaded with the camera on its start point `start`. An unknown
    /// world or start point is a warning and nothing changes. Game time stays (it is not part of a world).
    void requestWorldChange(std::string world, std::string start);
    /// The job system ([jobs] threads: 0 = automatic, 1 = serial; perf.md part C). Valid after init().
    [[nodiscard]] JobSystem& jobs() noexcept { return *m_jobs; }
    /// Game time (global across worlds): day, time of day, speed; jumps with setTime/advanceTo.
    [[nodiscard]] world::GameTime& gameTime() noexcept { return m_gameTime; }
    /// Light, fog and sky of the last frame (from the day cycle).
    [[nodiscard]] const render::Environment& environment() const noexcept { return m_environment; }
    /// The spell a rune or scroll casts (M12); nullopt for other items.
    [[nodiscard]] std::optional<gameplay::SpellInfo> spellOfItem(std::string_view item) const;
    /// Starts the effect data/fx/<name>.toml (M12); nullopt if there is none.
    std::optional<u32> startEffect(std::string_view name, const Vec3& at,
                                   const Vec3& direction = Vec3(0, 1, 0));
    [[nodiscard]] const render::ParticleSystem& particles() const noexcept { return m_particles; }
    /// The mixer (M13); nullptr when audio is off.
    [[nodiscard]] const audio::AudioSystem* audio() const noexcept { return m_audio ? &*m_audio : nullptr; }
    /// The music (M13 C); null without sound or data/music.toml.
    [[nodiscard]] const audio::MusicPlayer* music() const noexcept { return m_music ? &*m_music : nullptr; }
    /// A face morph's weight ("vis_aa" ...) of the hero ("hero") or an NPC; 0 without a face (tests, debug).
    [[nodiscard]] f32 faceWeight(std::string_view who, std::string_view morph);
    /// How often the sound `name` was started (tests, diagnostics).
    /// The ambience playing now (M13 part B); empty: none.
    [[nodiscard]] const std::string& ambience() const noexcept { return m_ambience.name; }
    /// In a room: the ambience outside, heard quietly and muffled; empty outside.
    [[nodiscard]] const std::string& ambienceOutside() const noexcept { return m_ambience.outside; }
    /// The rain layer playing now (M17 R): amb_rain, amb_rain_roof (indoors) or empty.
    [[nodiscard]] const std::string& rainSound() const noexcept { return m_rainSound.name; }
    /// Volume of the ambience's wind loop (amb_wind) now: follows the weather's wind (M17 W).
    [[nodiscard]] f32 windLoopVolume() const noexcept { return m_windLoopVolume; }
    /// The occlusion of a 3D sound the engine started (0 open .. 1 muffled).
    [[nodiscard]] f32 soundMuffle(audio::SoundId id) const noexcept
    {
        return m_audio ? m_audio->muffle(id) : 0.0f;
    }
    [[nodiscard]] u32 soundsPlayed(std::string_view name) const
    {
        const auto it = m_soundsPlayed.find(name);
        return it != m_soundsPlayed.end() ? it->second : 0;
    }
    /// The daylight (window) lights at the current time: the sky ambient's colour, intensity times its
    /// brightness relative to noon (components.light.daylight, world.md).
    [[nodiscard]] std::vector<render::PointLight> daylightLights() const;
    /// The rooms (zones of type indoor) nearest to `point`, at most render::kMaxIndoorVolumes, each with its
    /// ambient factor (zone `daylight`, else environment.toml [indoor] by window lights; world.md "Zonen").
    [[nodiscard]] std::vector<render::IndoorVolume> nearestIndoorVolumes(const Vec3& point) const;
    /// Every indoor box of the world with its ambient factor, in zone order (cached; rebuilt when zones,
    /// lights or environment.toml change).
    [[nodiscard]] const std::vector<render::IndoorVolume>& indoorRooms() const;
    [[nodiscard]] const render::Sky& sky() const noexcept { return m_sky; }
    /// Writes the scene's world vobs with the loaded world's terrain, waynet, zones and generator head as
    /// .g7world (--save-world, editor).
    [[nodiscard]] Result<void> saveWorld(const fs::Path& path) const;
    /// Registers a tool (the editor) that runs every frame; it must outlive the engine's frames.
    void addTool(EngineTool& tool);
    /// After the scene changed (editor): render instances and lights rebuilt from it (models cached).
    [[nodiscard]] Result<void> refreshScene();
    /// The loaded world without its vobs (terrain, waynet, zones, generator head).
    [[nodiscard]] const world::WorldFile& worldFile() const noexcept { return m_worldFile; }
    /// Replaces the world's waynet (editor, M16 part B): checked and sorted, the path finding rebuilt, saved
    /// with the world. Fails (and keeps the old one) for a broken waynet. NPC routes planned before are
    /// dropped.
    [[nodiscard]] Result<void> setWaynet(world::WaynetData waynet);
    /// Replaces the world's zones (editor, M16 part C): each checked like reading does; fails and keeps the
    /// old ones if one is broken. Rooms, music and ambience follow from the next frame on; saved with the
    /// world.
    [[nodiscard]] Result<void> setZones(std::vector<world::Zone> zones);
    /// For the editor (M16 part C), by name and sorted: the ambiences of data/ambient.toml, the music themes
    /// of data/music.toml, and the global functions the loaded scripts define (empty without scripts).
    [[nodiscard]] std::vector<std::string> ambienceNames() const;
    [[nodiscard]] std::vector<std::string> musicThemes() const;
    [[nodiscard]] std::vector<std::string> scriptFunctions() const;
    [[nodiscard]] bool hasScripts() const noexcept;
    /// For the editor (M16 part D): the Lua `Mob` definitions as the engine reads them (gameplay.md), sorted
    /// by name; the mob types of data/mobs.toml; a type's user slots (mob space: feet, view direction); the
    /// names of the script instances of a kind ("Npc", "Item"); the guilds (keys of the Lua table `Guilds`).
    [[nodiscard]] std::vector<MobDefinitionInfo> mobDefinitions() const;
    [[nodiscard]] std::vector<std::string> mobTypeNames() const;
    [[nodiscard]] std::vector<std::pair<Vec3, Vec3>> mobTypeSlots(std::string_view type) const;
    [[nodiscard]] std::vector<std::string> scriptInstanceNames(std::string_view kind) const;
    [[nodiscard]] std::vector<std::string> guildNames() const;
    /// [render] max_lights, light_distance, window_light_radius (E1): what a frame takes.
    [[nodiscard]] const render::LightBudget& lightBudget() const noexcept { return m_lightBudget; }
    /// For the editor (M16 part E), queries without side effects: the loaded `Routine` instances (sorted by
    /// name), the world's NPCs with their routines, where a routine place lies (way point or freepoint, as
    /// NPCs walk there), and the names of the globals starting with `prefix` (the "zs_" states).
    [[nodiscard]] std::vector<RoutineInfo> routines() const;
    [[nodiscard]] std::vector<NpcRoutineInfo> npcRoutines() const;
    [[nodiscard]] std::optional<Vec3> routinePlace(std::string_view at) const { return navigationTarget(at); }
    [[nodiscard]] std::vector<std::string> scriptGlobalNames(std::string_view prefix) const;
    /// Writes a script (VFS "scripts/<relative>") into the folder scripts are written to
    /// (EngineConfig::extraScriptDirectory, else the scripts folder on disk) and loads the scripts anew.
    /// Fails for scripts from archives.
    [[nodiscard]] Result<void> writeScript(std::string_view relative, std::string_view text);
    /// Play-in-editor (M16 part E): the game as it is now is kept, the hero appears at `at` (feet, yaw from
    /// the rotation) or at the start point, the simulation runs. stopPlay puts the kept game back (world,
    /// NPCs, Story, time), removes the hero and the free camera stands at `camera`.
    [[nodiscard]] Result<void> startPlay(std::optional<Transform> at);
    [[nodiscard]] Result<void> stopPlay(const Transform& camera);
    [[nodiscard]] bool playing() const noexcept { return m_playSnapshot.has_value(); }
    /// The editor's routine ghost (M16 part E, decision 8): the Npc instance's real figure at rest at `feet`
    /// facing `yaw`; drawn with the creatures, no AI, not part of the game. nullopt hides it. Loaded once per
    /// NPC; false if the figure cannot be loaded.
    struct GhostFigure
    {
        std::string npc;
        Vec3 feet{0.0f};
        f32 yaw = 0.0f;
    };
    bool setGhostFigure(std::optional<GhostFigure> ghost);
    [[nodiscard]] bool ghostFigureShown() const noexcept;
    /// The empty nodes of a .glb whose names start with `prefix` and their placement in the model (editor,
    /// ADR 0023: VOB_ markers). Empty for other files.
    struct ModelMarker
    {
        std::string name;
        Mat4 local{1.0f};
        std::string extras; ///< the node's glTF extras as JSON text (dungeon D7), empty: none
    };
    [[nodiscard]] Result<std::vector<ModelMarker>> modelMarkers(std::string_view path,
                                                                std::string_view prefix) const;
    /// The mesh nodes of a .glb whose extras hold `key` (dungeon D7: `mover`); empty for other files.
    [[nodiscard]] Result<std::vector<ModelMarker>> modelMeshExtras(std::string_view path,
                                                                   std::string_view key) const;
    /// Terrain editing (the editor's height brush, M16 part F2, ADR 0023). Worlds with a generator head
    /// (Leonberg: LGL heights from welt) are locked - terrainLock() says why, editableHeightfield() is null.
    [[nodiscard]] std::string terrainLock() const;
    [[nodiscard]] world::Heightfield* editableHeightfield() noexcept;
    /// After heights changed: the drawn terrain follows (cheap, during a stroke); the collision follows at
    /// terrainStrokeFinished().
    [[nodiscard]] Result<void> terrainHeightsChanged();
    void terrainStrokeFinished();
    /// A splat map as RGBA8 bytes on the CPU (channel k of map m = weight of layer 4m + k), to paint into;
    /// nullopt without one. After painting: terrainSplatChanged() uploads it.
    struct SplatView
    {
        std::span<u8> rgba;
        u32 width = 0;
        u32 height = 0;
    };
    [[nodiscard]] std::optional<SplatView> terrainSplat(u32 map) noexcept;
    [[nodiscard]] Result<void> terrainSplatChanged();
    [[nodiscard]] u32 terrainLayerCount() const noexcept;
    /// Writes the heights (.r16) and the splat maps (.png) over their sources on disk.
    [[nodiscard]] Result<void> saveTerrain();
    /// The editor's grass overlay (M17 G3, decision 9; world::grassOverlayPath): RGBA8 over the terrain's
    /// samples (R density, A coverage) on top of the generated grass mask. Paintable also where the terrain
    /// is locked (Leonberg): the generator never writes it. Loaded with the world if there is one, created
    /// empty (coverage 0) on first use; nullopt without terrain.
    [[nodiscard]] std::optional<SplatView> grassOverlay();
    /// After painting the overlay: the grass tiles touching this xz rectangle are rebuilt (they show the old
    /// grass until then); without one every tile (undo).
    void grassOverlayChanged(std::optional<std::pair<Vec2, Vec2>> area = std::nullopt);
    /// Writes the overlay next to the loose world file (`<world>.grass.png`).
    [[nodiscard]] Result<void> saveGrassOverlay();
    /// The overlay's VFS path for the loaded world (empty without one).
    [[nodiscard]] std::string grassOverlayPath() const;
    /// Disk file of the loaded world when it comes from a loose folder (editor saving); nullopt for
    /// archives and scenes.
    [[nodiscard]] std::optional<fs::Path> worldSourceFile() const;
    /// Render instances (one per drawn mesh vob) - picking in the editor.
    [[nodiscard]] std::span<const SceneInstance> instances() const noexcept { return m_instances; }
    /// VFS path of the loaded world (--world or the last level change); empty for scenes and models.
    [[nodiscard]] const std::string& worldPath() const noexcept { return m_worldPath; }
    /// Worlds left during this session whose state is kept (lower-case paths).
    [[nodiscard]] usize keptWorlds() const noexcept { return m_leftWorlds.size(); }
    [[nodiscard]] usize loadedModels() const noexcept { return m_models.size(); }
    /// Trigger volumes of the world (fed with the camera until the player exists).
    [[nodiscard]] const world::TriggerSystem& triggers() const noexcept { return m_triggers; }
    /// Who the camera is for the triggers.
    static constexpr world::VobId kCameraProbe{~0ull};
    /// The event net of the world (dungeon D1): relays, events on their way.
    [[nodiscard]] const world::EventNet& events() const noexcept { return m_events; }
    /// Sends `action` to the vob named `target` (Lua `send`): handled in the next fixed step. Doors
    /// (open/close/toggle/trigger/lock/unlock) and relays act; every event for a non-relay reaches Lua as
    /// dungeon_event(target, action, source). Errors: an unknown action.
    [[nodiscard]] Result<void> sendEvent(std::string_view target, std::string_view action,
                                         std::string_view source = "lua");
    /// Whether the teleporter (a trigger with `teleport`, dungeon D4) of that name is on; nullopt: none.
    [[nodiscard]] std::optional<bool> teleportActive(std::string_view name) const;
    /// How white or black the screen is now (dungeon D4 fades), 0..1.
    [[nodiscard]] f32 screenFade() const noexcept
    {
        return m_screenFade.total > 0.0f ? m_screenFade.seconds / m_screenFade.total : 0.0f;
    }
    /// Whether the pressure plate (a trigger with `plate`, dungeon D3) of that name is pressed.
    [[nodiscard]] bool platePressed(std::string_view name) const;
    /// A moving part (dungeon D2) by vob name, nullopt if there is none.
    [[nodiscard]] std::optional<MoverInfo> moverInfo(std::string_view name) const;
    /// Editor preview (dungeon D7): puts the moving part `name` at once open (true), shut (false) or into the
    /// other state (nullopt) - no steps, no sound. False if there is no moving part of that name.
    bool previewMover(std::string_view name, std::optional<bool> open);
    /// Every moving part back to its state in the world file at once (the editor before it edits or saves).
    void resetMovers();
    /// Shader programs (with hot-reload), or nullptr without rendering.
    [[nodiscard]] render::ShaderLibrary* shaders() noexcept { return m_shaders.get(); }
    /// The game window, or nullptr when headless / before init().
    [[nodiscard]] platform::Window* window() noexcept { return m_window.get(); }
    /// Input state of the current frame (stays empty when headless).
    [[nodiscard]] const platform::Input& input() const noexcept { return m_input; }
    /// Bindings of the active control scheme.
    [[nodiscard]] const platform::ActionMap& actions() const noexcept { return m_actions; }
    /// Debug lines, shapes and text (drawn while the overlay is on, toggled with the debug_draw action).
    [[nodiscard]] render::DebugDraw& debugDraw() noexcept { return m_debugDraw; }
    [[nodiscard]] bool debugOverlay() const noexcept { return m_debugOverlay; }
    void setDebugOverlay(bool enabled) noexcept;
    /// ImGui debug panels (toggled with the debug_ui action, F1); only with rendering.
    [[nodiscard]] bool debugUiVisible() const noexcept { return m_debugUiVisible; }
    /// The game UI's screens (M14): the top one gets the UI input; a blocking one takes the game controls
    /// away.
    [[nodiscard]] ui::ScreenStack& screens() noexcept { return m_screens; }
    /// The loaded game UI (style, layout, texts, fonts), or nullptr if it failed to load.
    [[nodiscard]] const ui::UiResources* gameUi() const noexcept { return m_gameUi ? &*m_gameUi : nullptr; }
    /// The HUD as last laid out (M14 part C): bars, focus name, messages, subtitles.
    [[nodiscard]] const ui::Hud& hud() const noexcept { return m_hud; }
    /// Messages to the player top centre (F7; notices and Lua screen_message).
    [[nodiscard]] const ui::MessageQueue& screenMessages() const noexcept { return m_messages; }
    /// Shouts and other spoken lines outside dialogues as subtitles (F6).
    [[nodiscard]] const ui::SubtitleQueue& subtitles() const noexcept { return m_subtitles; }
    /// Shows a message top centre for `seconds` (F7).
    void showScreenMessage(std::string text, f32 seconds = 3.0f);
    /// In the main menu (M14 part F): the menu world without a player, the camera flight, the menu music.
    [[nodiscard]] bool inMainMenu() const noexcept { return m_menuMode; }
    /// A world is being loaded behind the loading screen.
    [[nodiscard]] bool loading() const noexcept { return m_loadJob.has_value(); }
    /// The pause menu (Esc in the game); nothing in the main menu or while loading.
    void openPauseMenu();

    // Save slots (M15 part D, EngineSaveSlots.cpp)
    /// Saves into a slot ("slot_01" .. "slot_15", "quick", "auto"); errors: not now (S1), writing failed. The
    /// player gets a notice either way.
    Result<void> saveGame(std::string_view slot);
    /// Loads a slot behind the loading screen (applied in the next frames). Errors: no such save, damaged.
    Result<void> loadGame(std::string_view slot);
    /// Why saving is not possible now (a UI text key), empty: it is (S1).
    [[nodiscard]] std::string saveBlocker() const;
    [[nodiscard]] fs::Path saveDirectory() const;
    [[nodiscard]] f64 playSeconds() const noexcept { return m_playSeconds; }
    [[nodiscard]] const std::vector<u8>& thumbnailPng() const noexcept { return m_thumbnailPng; }
    /// Loads [game] world at [game] start with the player, behind the loading screen.
    void startNewGame();
    void setDebugUiVisible(bool visible) noexcept;
    /// Collision of the loaded world (terrain, mesh vobs, ground plate) for queries. Kept in step with
    /// the scene: rebuilt before the next simulation step after instances change, and right after
    /// loading a world. Body user data: the vob id (0 for terrain and ground plate).
    [[nodiscard]] const physics::PhysicsWorld& physics() const noexcept { return m_physics; }
    /// The player's character, or nullptr without a player (no start point, editor, benchmark).
    [[nodiscard]] const physics::CharacterController* player() const noexcept
    {
        return m_player.valid() ? &m_player : nullptr;
    }
    /// True while the player drives the camera; false in the free debug camera (debug_fly, F3).
    [[nodiscard]] bool playerCameraActive() const noexcept { return m_player.valid() && !m_flyMode; }
    /// Fly mode (debug_fly, F3, --fly): the free camera with mouse look; with a player it waits meanwhile.
    [[nodiscard]] bool flyMode() const noexcept { return m_flyMode; }
    void setFlyMode(bool on);
    /// The current view as start options (what copy_position, F6, copies).
    [[nodiscard]] std::string viewLine() const;
    [[nodiscard]] const gameplay::PlayerMovement& playerMovement() const noexcept { return m_movement; }
    [[nodiscard]] const gameplay::MovementSettings& movementSettings() const noexcept
    {
        return m_movementSettings;
    }
    /// Turns the player to `yaw` (radians, 0 = -Z) at once (autopilot); movement keeps its speed.
    void steerPlayer(f32 yaw);
    /// The last landing of the player (nullopt before the first).
    [[nodiscard]] const std::optional<PlayerLanding>& lastLanding() const noexcept { return m_lastLanding; }
    /// Saves the next rendered frame as PNG (no effect without rendering).
    void requestScreenshot(fs::Path file) { m_screenshotRequest = std::move(file); }
    /// Puts the player's feet at `feet` facing `yaw` (radians, 0 = -Z), motion stopped; debugging, tests.
    void teleportPlayer(const Vec3& feet, f32 yaw);
    /// State of the hero's animation state machine ("move", "jump" ...); empty without an animated figure.
    [[nodiscard]] std::string_view playerAnimationState() const noexcept;
    /// The clip of the hero's overlay (gesture, torch pose) while it plays; empty otherwise.
    [[nodiscard]] std::string_view playerOverlayClip() const noexcept;
    /// VFS path of the animated hero figure; empty without one.
    [[nodiscard]] std::string_view playerFigurePath() const noexcept;
    /// Hangs the model at `modelPath` (VFS) at a socket bone of the hero ("socket_hand_r" ...), replacing
    /// what the socket held; drawn with the figure, shadows included. Errors: no figure, no such socket or
    /// model.
    [[nodiscard]] Result<void> attachToPlayer(std::string_view socket, std::string_view modelPath);
    /// The same for a model made in code (tests, debug UI); `name` for the log.
    [[nodiscard]] Result<void> attachToPlayer(std::string_view socket, const asset::MeshData& mesh,
                                              std::string_view name);
    void detachFromPlayer(std::string_view socket);
    /// World transform of a socket in the pose of the last fixed step (nullopt: no figure or socket).
    [[nodiscard]] std::optional<Mat4> playerSocketTransform(std::string_view socket) const;
    /// World transform of the model held at a socket, its attachment offset included (nullopt: none held).
    [[nodiscard]] std::optional<Mat4> playerAttachmentTransform(std::string_view socket) const;
    /// The hero's head turns towards this world point (within limits); nullopt: straight ahead.
    void setPlayerLookTarget(std::optional<Vec3> target);
    /// Face: "angry", "friendly", "fear", "pain", "sleep" or "" (neutral); false for an unknown name.
    bool setPlayerExpression(std::string_view name, f32 weight = 1.0f);
    void setPlayerTalking(bool talking);
    /// Face morph weights of the hero (animation::FaceMorph order); empty without a figure.
    [[nodiscard]] std::span<const f32> playerFaceWeights() const noexcept;
    /// Current head turn of the hero in degrees (positive: towards the figure's left).
    [[nodiscard]] f32 playerLookYawDegrees() const noexcept;
    /// Heroes assembled from parts ([game] hero = "...figure.toml"): swaps a part ("body", "head", "hair",
    /// "beard"; paths relative to characters/, empty removes hair or beard) or all garments ("cloth" pieces,
    /// armour, headgear) and rebuilds the figure; the animation goes on. Errors leave the figure as it was.
    [[nodiscard]] Result<void> setPlayerPart(std::string_view role, std::string_view partPath);
    [[nodiscard]] Result<void> setPlayerCloth(std::span<const std::string> partPaths);
    /// The parts the hero wears (nullopt: no figure, or an assembled .glb).
    [[nodiscard]] std::optional<asset::FigureManifest> playerFigureManifest() const;
    /// Triangles of the hero figure drawn (LOD 0; 0 without rendering).
    [[nodiscard]] usize playerFigureTriangles() const noexcept;

    /// Animals for tests and the debug UI until M9 brings monsters (AI, collision, vobs): "wolf", "keiler",
    /// "laufvogel" at `feet` facing `yaw` (radians, 0 = -Z, positive left); moved by their clips' root
    /// motion, on the ground. Gone with the world. Returns the creature's id.
    [[nodiscard]] Result<u32> spawnCreature(std::string_view species, const Vec3& feet, f32 yaw);
    void removeCreatures();
    /// speed: m/s ahead (blend stand, walk, run); turn: -1 left, 1 right (turns on the spot while held).
    void setCreatureMove(u32 id, f32 speed, f32 turn = 0.0f);
    /// "attack_1", "attack_2", "hit", "threaten" (once), "eat", "sleep", "stop", "die", "revive"; false:
    /// unknown.
    bool creatureAction(u32 id, std::string_view action);
    /// Every action in turn (walk, run, turns, attacks, threaten, hit, eat, sleep, die, revive), for checking
    /// clips.
    void setCreatureShowcase(u32 id, bool on);
    [[nodiscard]] usize creatureCount() const noexcept;
    /// Creatures the AI LOD simulates this step (walked and animated; M17 perf).
    [[nodiscard]] usize simulatedCreatureCount() const noexcept;
    /// A digest of every creature's simulated state (position, yaw, animation state and pose, face, fight,
    /// the last clip events): the same run with 1 and with several job threads must give the same value (M17
    /// perf C2, tests).
    [[nodiscard]] u32 creatureDigest() const;
    [[nodiscard]] std::string_view creatureState(u32 id) const noexcept;
    [[nodiscard]] std::optional<Vec3> creaturePosition(u32 id) const;
    [[nodiscard]] f32 creatureYaw(u32 id) const noexcept;

    /// Scripts (M7): runs a console line (Lua; an expression shows its value) and adds it with its result to
    /// the console; also for tests and tools.
    Result<script::Value> runConsoleLine(std::string_view line);
    [[nodiscard]] const std::vector<std::string>& consoleLines() const noexcept;
    void setConsoleOpen(bool open) noexcept;
    [[nodiscard]] bool consoleOpen() const noexcept { return m_consoleOpen; }
    /// The script VM of the session (nullptr before init).
    [[nodiscard]] const script::ScriptVm* scripts() const noexcept;
    /// docs/script-api.md: every engine function and event scripts can use.
    [[nodiscard]] std::string scriptApiMarkdown() const;
    /// Loads the changed scripts again (also done by itself in development builds); the story variables stay.
    void reloadScripts();
    /// Items placed by `insert` since the start (tests).
    [[nodiscard]] u32 insertedItemCount() const noexcept { return m_insertedItems; }
    /// The hero's character (M8): Npc "pc_hero" from the scripts; nullptr without it.
    [[nodiscard]] const gameplay::Character* hero() const noexcept;

    /// Levels of detail of static models (asset.md "Detailstufen"): thresholds, forcing (--lod, debug UI).
    [[nodiscard]] const render::LodSettings& lodSettings() const noexcept { return m_lodSettings; }
    void setForcedLod(i32 lod) noexcept { m_lodSettings.forced = lod < 0 ? -1 : std::min(lod, 2); }
    /// Instances drawn per level in the last frame's main pass.
    [[nodiscard]] const std::array<u32, 3>& lodCounts() const noexcept { return m_lodCounts; }

    // NPC navigation (M9 part A, EngineNpcs.cpp)
    /// The world's waynet (empty without a waynet block).
    [[nodiscard]] const ai::Waynet& waynet() const noexcept { return m_waynet; }
    /// Sends an NPC walking (or running) to a way point or freepoint by name, without regard to case; it
    /// plans a route over the waynet (straight where nothing is in the way). Errors: not an NPC, unknown
    /// target, no way.
    [[nodiscard]] Result<void> npcGoTo(u32 id, std::string_view target, bool run = false);
    /// The same to a position (the player ...); `label` names it in npc_arrived.
    [[nodiscard]] Result<void> npcGoToPosition(u32 id, const Vec3& goal, std::string_view label,
                                               bool run = false);

    // Perception (M9 part C, EnginePerception.cpp)
    /// A noise NPCs may hear: within `radius` (times their hearing) they get assess_noise(npc, kind, x, y,
    /// z).
    void emitNoise(const Vec3& at, f32 radius, std::string_view kind);
    /// The radius of a noise kind from the scripts (Perception.noise.<kind>), 0 if none.
    [[nodiscard]] f32 noiseRadius(std::string_view kind) const;
    /// Whether the NPC sees the player now (cone, range - shorter when sneaking or at night -, line of
    /// sight).
    [[nodiscard]] bool npcSeesPlayer(u32 id) const;
    /// The hero's drawn weapon: 0 none, 1 one-handed, 2 fists.
    [[nodiscard]] u8 weaponMode() const noexcept { return m_weaponMode; }
    /// The light spell (EngineSpellLight.cpp): seconds the orb still shines (0: none), where it hovers,
    /// whether it hovers over the shoulder (the left hand busy), and its point light this step (nullopt:
    /// none).
    [[nodiscard]] f32 lightSecondsLeft() const noexcept;
    [[nodiscard]] std::optional<Vec3> lightOrbPosition() const;
    [[nodiscard]] bool lightOrbAtShoulder() const noexcept;
    [[nodiscard]] std::optional<render::PointLight> lightOrbLight() const;
    /// Draws the equipped melee weapon (fists without one) or puts it away.
    void toggleWeapon();
    /// The figure's "draw"/"sheath" events: the weapon model appears in or leaves the hand.
    void weaponEvent(std::string_view event);
    /// Whether the hero's figure holds a model at this socket (sword in socket_hand_r ...).
    [[nodiscard]] bool playerHolds(std::string_view socket) const;
    [[nodiscard]] bool npcWalking(u32 id) const noexcept;
    /// The first inserted NPC of an Npc instance.
    [[nodiscard]] std::optional<u32> npcByInstance(std::string_view instance) const noexcept;
    // Dialogues (M10 part A, EngineDialog.cpp)
    /// Starts talking to an NPC: an important Info runs first, then the menu of Infos.
    [[nodiscard]] Result<void> startDialog(u32 npc);
    [[nodiscard]] bool inDialog() const noexcept { return m_dialog.has_value(); }
    /// The weather (M17 E1): its state and course, and what it is at the current game time.
    [[nodiscard]] const world::Weather& weather() const noexcept { return m_weather; }
    /// Sets the weather state at once, as if it had lasted a while (wet surfaces like --weather), and locks
    /// or unlocks its course (perf scenarios, MD0). False for an unknown state (nothing changes).
    [[nodiscard]] bool setWeatherSettled(std::string_view name, bool lock);
    /// In a world without sky (dungeon D7b: `environment`) calm: no rain, wind, lightning or wetness; the
    /// weather's state runs on and comes back outside.
    [[nodiscard]] world::WeatherSample weatherNow() const
    {
        world::WeatherSample sample = m_weather.sample(m_gameTime.clock());
        if (m_worldFile.environment)
        {
            const std::string_view state = sample.state;
            sample = {};
            sample.state = state;
        }
        return sample;
    }
    /// Wind (M17 W): the wind the shaders and particles get this frame - direction, strength and gusts from
    /// the weather; strength 0 with [render] wind = false (vegetation and signs stand still).
    [[nodiscard]] render::WindFrame windNow() const;
    [[nodiscard]] bool windEnabled() const noexcept { return m_windEnabled; }
    /// Rain (M17 R): streaks drawn last frame (0: dry or [render] weather = false) and the rain map.
    [[nodiscard]] u32 rainStreaksDrawn() const noexcept { return m_rainDrawn; }
    /// Thunderstorm (M17 G): flashes so far, the last one, how bright it lights the world now (0..1), the
    /// delay of the last thunder (seconds).
    [[nodiscard]] u32 lightningCount() const noexcept { return m_flashCount; }
    [[nodiscard]] const std::optional<world::Lightning>& lastLightning() const noexcept { return m_flash; }
    [[nodiscard]] f32 lightningNow() const noexcept;
    [[nodiscard]] f32 lastThunderDelay() const noexcept { return m_lastThunderDelay; }
    /// Spell glow (M17 part G): how "hero" or an NPC glows now (casting, a spell's hit, burning, asleep).
    [[nodiscard]] render::FigureGlow figureGlow(std::string_view who);
    [[nodiscard]] const render::SpellFxSettings& spellFx() const noexcept { return m_spellFx; }
    /// Spell distortion (M17 part V): distorting particles drawn last frame (0: the pass was skipped), the
    /// picture's wobble now (0..1, the hero changes shape).
    [[nodiscard]] u32 distortionDrawn() const noexcept { return m_distortionDrawn; }
    [[nodiscard]] f32 wobble() const noexcept;
    [[nodiscard]] const render::RainRenderer& rain() const noexcept { return m_rain; }
    /// Grass fields (M17 G1): the quality now ([render] grass, auto resolved), the tiles around the camera,
    /// what the last frame drew.
    [[nodiscard]] render::GrassQuality grassQuality() const noexcept { return m_grassQuality; }
    [[nodiscard]] const render::GrassRing& grassRing() const noexcept { return m_grassRing; }
    [[nodiscard]] const render::GrassStats& grassStats() const noexcept { return m_grass.stats(); }
    /// M17 windows F2: the reflection probes of the world (empty: none placed or window reflections below
    /// medium), their schedule (slots, finished ones) and how many faces the last frame drew.
    [[nodiscard]] std::span<const render::ReflectionProbe> reflectionProbes() const noexcept
    {
        return m_probes.schedule().probes();
    }
    [[nodiscard]] const render::ProbeSchedule& probeSchedule() const noexcept { return m_probes.schedule(); }
    [[nodiscard]] u32 probeFacesLastFrame() const noexcept { return m_probeFacesDrawn; }
    /// Figures and lying items the grass makes way for this frame (decisions 4, 5): x, y, z, radius.
    [[nodiscard]] std::span<const Vec4> grassBenders() const noexcept { return m_grassBenders; }
    [[nodiscard]] std::span<const Vec4> grassShorteners() const noexcept { return m_grassShorteners; }
    /// The player camera: 0 outside .. 1 inside (indoor profile, [camera.indoor]); its distance behind the
    /// target.
    [[nodiscard]] f32 playerIndoorBlend() const noexcept { return m_indoorBlend; }
    /// The point lights of the last frame drawn (selectFrameLights; tests, overlay).
    [[nodiscard]] const render::LightList& frameLights() const noexcept { return m_frameLights; }
    /// The world's lights as loaded (light vobs; window lights in daylightLights).
    [[nodiscard]] usize worldLightCount() const noexcept { return m_lights.size() + m_daylightLights.size(); }
    /// 0 .. 1: the combat profile of the camera ([camera.combat], M11 K5).
    [[nodiscard]] f32 playerCombatBlend() const noexcept { return m_combatBlend; }
    [[nodiscard]] f32 playerCameraDistance() const noexcept { return m_playerCamera.distance(); }
    /// K5: the enemy the hero has locked while his weapon is drawn (its Npc instance).
    [[nodiscard]] std::optional<std::string> heroCombatTarget() const;
    /// K7: takes `count` (0: all) of `item` from a knocked out or dead NPC next to the hero; returns how
    /// many.
    Result<u32> loot(std::string_view npc, std::string_view item, u32 count);
    /// Picks the n-th entry (from 0) of the menu shown (an Info, an answer, "Ende").
    void dialogChoose(usize index);
    /// Skips the line being said.
    void dialogSkip();
    void endDialog();
    // Trading (M10 part C, EngineTrade.cpp)
    [[nodiscard]] bool trading() const noexcept { return m_trade.has_value(); }
    [[nodiscard]] Result<void> tradeBuy(std::string_view item, u32 count = 1);
    [[nodiscard]] Result<void> tradeSell(std::string_view item, u32 count = 1);
    void closeTrade();
    // Diary (M10 part D, EngineDiary.cpp)
    void setDiaryOpen(bool open) noexcept { m_diaryOpen = open; }
    /// The character sheet (M14 part E, action status).
    void setStatusOpen(bool open) noexcept { m_statusOpen = open; }
    [[nodiscard]] bool statusOpen() const noexcept { return m_statusOpen; }
    /// Shows a map picture (VFS path) as the map screen (M14 part E; map items, Lua map_open).
    Result<void> openMap(std::string title, std::string image);
    [[nodiscard]] bool mapOpen() const noexcept { return m_map.has_value(); }
    [[nodiscard]] bool diaryOpen() const noexcept { return m_diaryOpen; }
    /// What the diary shows (from Story): chapter, quests by status with their entries, notes by topic; texts
    /// in the UI language.
    struct DiaryData
    {
        std::string chapter;
        struct Topic
        {
            std::string name; ///< the quest, or the topic of notes
            std::vector<std::string> entries;
        };
        std::vector<Topic> running;
        std::vector<Topic> done;
        std::vector<Topic> failed;
        std::vector<Topic> notes;
    };
    [[nodiscard]] DiaryData diaryData() const;
    /// The UI language (`[ui] language`: "de", "en").
    [[nodiscard]] std::string language() const;
    /// The credits screen's text (release.md decision 10): licenses.toml and THIRD_PARTY_NOTICES.txt of the
    /// package, in development those of the repository.
    [[nodiscard]] std::string creditsText() const;
    /// A content text of the scripts (German inline, E2) in the UI language: its translation from
    /// text/script.<language>.json, else the German text (M14 part G).
    [[nodiscard]] std::string contentText(std::string_view german) const;
    /// A UI text by key from text/ui.<language>.toml with "{name}" placeholders filled in (also headless).
    [[nodiscard]] std::string uiText(std::string_view key,
                                     std::initializer_list<ui::TextArg> args = {}) const;
    [[nodiscard]] const ui::Strings& uiStrings() const noexcept { return m_uiStrings; }
    /// Why a cast fails, for the player (Z5).
    [[nodiscard]] std::string castBlockedText(const gameplay::CastBlock& block) const;
    /// What the item screen says when an action failed: the notice it gave since `noticesBefore`, else
    /// "cannot".
    [[nodiscard]] std::string failureMessage(u64 noticesBefore) const;
    /// Price of one piece: the hero buys (full value x Trade.sell_factor) or sells (x Trade.buy_factor).
    [[nodiscard]] i64 tradePrice(std::string_view item, bool heroBuys) const;
    /// Whether one can walk straight from a to b (a sphere at knee-to-hip height meets nothing).
    [[nodiscard]] bool walkableLine(const Vec3& a, const Vec3& b) const;

    // Items, focus, picking up (M8 part B, EngineItems.cpp)
    /// Items lying in the world (item vobs of the world file plus those inserted or dropped).
    [[nodiscard]] std::vector<WorldItemInfo> worldItems() const;
    /// Puts an item vob (runtime id) into the world; the Item instance must exist.
    /// An item vob with its whole transform; `fixedId` (runtime range) puts a saved one back (M15).
    [[nodiscard]] Result<world::VobId> spawnItemAt(std::string_view instance, u32 count,
                                                   const Transform& transform, world::VobId fixedId);
    [[nodiscard]] Result<world::VobId> spawnItem(std::string_view instance, u32 count, const Vec3& at,
                                                 f32 yaw = 0.0f);
    /// The focus of the last frame (hero only; none in fly mode).
    [[nodiscard]] std::optional<FocusInfo> focus() const;
    /// Recomputes the focus now (normally once per frame after the simulation).
    void updateFocus();
    /// What the action key does with an item in focus: starts picking it up (it reaches the inventory with
    /// the animation's "pickup" event, or after a moment without one). Errors: nothing to pick up, already
    /// busy.
    [[nodiscard]] Result<void> pickUpFocus();
    [[nodiscard]] bool pickingUp() const noexcept { return m_pickup.has_value(); }
    /// Puts `count` of the hero's items on the ground in front of him.
    [[nodiscard]] Result<void> dropItem(std::string_view instance, u32 count = 1);
    [[nodiscard]] bool inventoryOpen() const noexcept { return m_inventoryOpen; }
    void setInventoryOpen(bool open) noexcept;
    [[nodiscard]] const gameplay::FocusSettings& focusSettings() const noexcept { return m_focusSettings; }

    // Mobs (M8 part C, EngineMobs.cpp)
    /// The hero walks to the nearest slot of the mob and uses it: enter clip, loop (chest: its contents next
    /// to the inventory), leave clip. A locked mob opens with its key; with a lockpick the lockpicking
    /// starts. Errors: busy, no such mob, no slot, locked without key and lockpick ("locked").
    [[nodiscard]] Result<void> useMob(world::VobId vob);
    [[nodiscard]] Result<void> useFocusedMob();
    /// "approach", "picklock", "enter", "loop", "leave" while using a mob.
    [[nodiscard]] std::optional<std::string_view> mobPhase() const noexcept;
    void mobCommand(MobCommand command);
    [[nodiscard]] std::optional<MobInfo> mobInfo(world::VobId vob) const;
    /// The mob vob of this name ("LAGER_TRUHE").
    [[nodiscard]] std::optional<world::VobId> findMob(std::string_view vobName) const;
    [[nodiscard]] Result<void> takeFromMob(world::VobId vob, std::string_view item, u32 count = 1);
    [[nodiscard]] Result<void> putIntoMob(world::VobId vob, std::string_view item, u32 count = 1);
    /// Numbers in [0, 1) for chances (lockpicks breaking); tests set a fixed one.
    void setRandomSource(std::function<f32()> random) { m_random = std::move(random); }
    /// What the hero can choose at the mob now (anvil: recipes for which he has the material, bed: until when
    /// to sleep); empty when there is nothing to choose (M8 part C2).
    [[nodiscard]] std::vector<std::string> mobChoices() const;
    /// Picks option `index` of mobChoices(): the anvil forges the recipe (its strikes, then the items
    /// change), the bed sleeps until that hour (hit points and mana full) and the hero gets up.
    [[nodiscard]] Result<void> chooseMobOption(usize index);
    // Using items, pickpocketing (M8 part D, EngineUse.cpp)
    /// The hero uses an item: food and potions take effect at the "use" event of t_eat / t_drink and are used
    /// up, documents open (t_read_scroll). Only while standing (else "Nicht jetzt.").
    [[nodiscard]] Result<void> useItem(std::string_view item);
    [[nodiscard]] bool usingItem() const noexcept { return m_itemUse.has_value(); }
    struct Document
    {
        std::string title;
        std::string text;
    };
    /// The document being read (window "Document"); nullopt when none is open.
    [[nodiscard]] std::optional<Document> document() const;
    void closeDocument() noexcept;
    /// The action key while sneaking on an NPC in focus (Gothic 1): needs the talent pickpocket; with
    /// dexterity
    /// >= the NPC's pickpocket_dex it takes one item not worn, otherwise the NPC notices. Once per NPC.
    [[nodiscard]] Result<void> pickpocketFocus();
    [[nodiscard]] bool pickpocketing() const noexcept { return m_pickpocket.has_value(); }
    /// An inserted NPC's inventory (nullopt for animals).
    [[nodiscard]] std::optional<std::vector<gameplay::ItemStack>> creatureInventory(u32 id) const;
    /// The last short message to the player ("Verschlossen.", "Der Dietrich ist abgebrochen."; also fly mode
    /// hints).
    [[nodiscard]] const std::string& lastNotice() const noexcept { return m_notice; }
    /// True while the player climbs a ledge (input is ignored until it stands on top).
    [[nodiscard]] bool playerClimbing() const noexcept { return m_climb.has_value(); }
    /// Swimming or diving (gameplay::WaterMode::Land on land), and the air left under water.
    [[nodiscard]] gameplay::WaterMode playerWaterMode() const noexcept { return m_swimmer.mode(); }
    [[nodiscard]] f32 playerAirSeconds() const noexcept { return m_swimmer.airSeconds(); }
    /// Hit points lost by drowning since the player was put into the world (hit points: M8).
    [[nodiscard]] f32 drownDamage() const noexcept { return m_drownDamage; }
    /// The water vobs of the loaded world.
    [[nodiscard]] const world::WaterBodies& water() const noexcept { return m_water; }
    /// Hit points the last fall cost (0: none yet or a harmless one); hit points themselves come with M8.
    [[nodiscard]] f32 lastFallDamage() const noexcept { return m_lastFallDamage; }
    /// Tests and demos: replaces the keyboard/mouse input of the player (nullopt: back to the actions).
    /// A jump in it counts once, when it turns on.
    void setPlayerInputOverride(std::optional<gameplay::MoveInput> input) { m_playerInputOverride = input; }
    /// The lights the monsters carry this frame (Creatures.<species>.glow: crystals, a weak spot, a lantern).
    [[nodiscard]] std::vector<render::PointLight> creatureLights() const;

private:
    void shutdown();
    [[nodiscard]] Result<void> initShaders();
    [[nodiscard]] Result<void> initSceneRendering();
    [[nodiscard]] Result<void> initViewMesh();
    [[nodiscard]] Result<void> initScene();
    [[nodiscard]] Result<void> initWorld();
    /// Builds the world from `file` (read from `path` or kept from an earlier visit) and puts the camera on
    /// the start point `start` (empty: the lowest id or the overview).
    [[nodiscard]] Result<void> loadWorld(const std::string& path, world::WorldFile file,
                                         std::string_view start);
    void unloadWorld();
    void performWorldChange();
    /// Rebuilds m_physics from the terrain and m_instances if they changed (EnginePhysics.cpp).
    void syncPhysics();
    // Player (EnginePlayer.cpp)
    void initPlayer();
    /// On the start point `start` (empty: the configured one, else the first).
    void spawnPlayer(std::string_view start = {});
    void removePlayer();
    void refreshMovementSettings();
    void updatePlayerInput(bool allowMouse, bool allowKeyboard);
    void fixedUpdatePlayer(f32 seconds);
    void updatePlayerCamera(f64 realSeconds);
    void drawPlayer(bool shadow, u32 cascade);
    void movePlayer(f32 seconds, const gameplay::MoveInput& input);
    void startClimb(const Vec3& from, const Vec3& to, gameplay::LedgeClass ledge);
    // Hero figure (EngineFigure.cpp)
    [[nodiscard]] Result<std::unique_ptr<PlayerFigure>> loadFigure(std::string_view path,
                                                                   std::string_view graphPath);
    void loadPlayerFigure();
    void resetPlayerAnimation();
    void animatePlayer(f32 seconds, const gameplay::MoveInput& input);
    [[nodiscard]] bool drawPlayerFigure(const Mat4& transform, bool shadow, u32 cascade);
    void drawPlayerSockets();
    void playerAnimationUi();
    [[nodiscard]] Mat4 playerFigureTransform() const;
    void preparePlayerPose(f32 alpha);
    /// `keep`: receives the handles of the parts (the figure holds them, so the cache keeps them).
    [[nodiscard]] Result<asset::SkinnedModelData>
    assembleFigureParts(const asset::FigureManifest& manifest,
                        std::vector<asset::Handle<asset::SkinnedModelData>>* keep = nullptr);
    [[nodiscard]] Result<void> uploadFigure(AnimatedFigure& figure, const asset::SkinnedModelData& data);
    using FigureGraphCallback =
        std::function<void(const animation::AnimGraph&, std::span<const asset::AnimationSetData* const>)>;
    /// Model (.glb or *.figure.toml), graph, clips, skeleton, animator, GPU side; `extra` sees the graph and
    /// sets.
    [[nodiscard]] Result<void> loadAnimatedFigure(AnimatedFigure& figure, std::string_view path,
                                                  std::string_view graphPath,
                                                  const FigureGraphCallback& extra = {});
    void prepareFigurePose(AnimatedFigure& figure, f32 alpha);
    void drawAnimatedFigure(AnimatedFigure& figure, const Mat4& transform, bool shadow, u32 cascade,
                            render::FigureGlow glow = {});
    // Spell glow (M17 part G, EngineSpellFx.cpp).
    void loadSpellFx();
    void flashSpellHit(u32 targetId, const gameplay::DamageByType& damage);
    void fixedUpdateGlow(f32 seconds);
    [[nodiscard]] render::FigureGlow glowFor(u32 id, const gameplay::SpellInfo* casting, u32 stages,
                                             bool asleep) const;
    [[nodiscard]] render::FigureGlow heroGlow() const;
    [[nodiscard]] render::FigureGlow creatureGlow(const Creature& c) const;
    static void applyGlowBones(AnimatedFigure& figure, render::FigureGlow& glow);
    // Animals (EngineCreatures.cpp)
    void fixedUpdateCreatures(f32 seconds);
    /// One clip event of creature `c` (fired after the parallel animation, in creature order; M17 perf C2).
    void creatureClipEvent(Creature& c, std::string_view clip, std::string_view event);
    /// Before drawing: the poses and skinning palettes of the creatures that may be drawn this frame (in
    /// view, or within the shadow distance when `shadows`), in parallel; the morph weights then go to the
    /// GPU.
    void prepareCreaturePoses(bool shadows);
    void drawCreatures(bool shadow, u32 cascade);
    /// Whether shadow cascade `i` is drawn this frame (m_cascades holds the fresh fit).
    [[nodiscard]] bool shadowRedraw(u32 i) const;
    [[nodiscard]] Result<u32> spawnAnimated(std::string_view label, std::string_view model,
                                            std::string_view graph, const Vec3& feet, f32 yaw);
    // Scripts (EngineScripts.cpp)
    void mountScripts();
    [[nodiscard]] Result<void> initScripts();
    void bindEngineFunctions();
    void updateScripts(f64 realSeconds);
    [[nodiscard]] std::string scriptStamp() const;
    [[nodiscard]] Result<void> insertInstance(std::string_view name, u32 count);
    void consolePrint(std::string line);
    void consoleUi();
    // Hero character (EngineHero.cpp)
    void buildHero();
    // NPC navigation (EngineNpcs.cpp)
    [[nodiscard]] std::optional<Vec3> navigationTarget(std::string_view name) const;
    void walkNpc(Creature& c, f32 seconds);
    /// Unlocked door mob (NPCs plan through it and open it).
    [[nodiscard]] bool passableDoor(u64 vob) const;
    [[nodiscard]] std::optional<Vec3> doorLeafCentre(u64 vob) const;
    /// Opens a closed door ahead of the walking NPC, closes the one behind it; true while it waits for one.
    /// Opens doors on c's way; true while it waits. backOff: where to step out of a swinging leaf's arc.
    bool npcDoors(Creature& c, Vec3& backOff);
    bool m_strictRoute = false; // the next route planned follows the waynet (a replan after being stuck)
    /// Spawns an Npc instance with its figure, capsule, values and routine.
    [[nodiscard]] Result<u32> spawnNpc(std::string_view name, const Vec3& at, f32 yaw);
    /// The figure an Npc instance wears (its own, one of its set, else the default).
    [[nodiscard]] std::string npcFigurePath(const script::Instance& npc, std::string_view name);
    // Behaviour (EngineAi.cpp)
    void fixedUpdateAi(Creature& c, f32 seconds);
    /// AI LOD by count ([ai] max_simulated): which creatures may be simulated this step
    /// (Creature::lodAllowed).
    void updateSimulationLimit();
    void perceive(Creature& c, f32 seconds);
    [[nodiscard]] bool seesPlayer(const Creature& c) const;
    /// The player did something (theft, used a mob) that NPCs who see it react to: `event`(npc, args...).
    void witnessed(std::string_view event, std::span<const script::Value> arguments,
                   std::string_view alsoNpc = {});
    /// The player entered a private area of `owner` (Npc instance or guild).
    void enteredPrivateArea(std::string_view owner, std::string_view area);
    [[nodiscard]] bool ownedBy(const Creature& c, std::string_view owner) const;
    void loadPerceptionSettings();
    void bindPerceptionFunctions();
    // Dialogues (EngineDialog.cpp)
    [[nodiscard]] std::vector<const script::Instance*> availableInfos(std::string_view npc, bool important);
    void runInfo(const script::Instance& info);
    void buildDialogMenu();
    void queueLine(std::string speaker, std::string text);
    void fixedUpdateDialog(f32 seconds);
    void dialogInput();
    void dialogPerception(Creature& c, f32 distance, bool sees);
    void presentLine(const struct DialogLineRef& line);
    void loadDialogPresentation();
    void loadTradeSettings();
    [[nodiscard]] Result<void> openTrade();
    [[nodiscard]] i64 itemValue(std::string_view item) const;
    [[nodiscard]] gameplay::Character* trader();
    void bindTradeFunctions();
    void bindDiaryFunctions();
    void stopTalking();
    /// Over the listener's shoulder at the speaker (M10 part B); in updatePlayerCamera.
    void updateDialogCamera(f32 seconds);
    void bindDialogFunctions();
    void updateRoutine(Creature& c);
    void beginState(Creature& c, std::string_view state, std::string_view at);
    void finishState(Creature& c);
    void runCommands(Creature& c, f32 seconds);
    bool startCommand(Creature& c);
    void releaseFreepoint(Creature& c);
    void npcSays(const Creature& c, std::string_view text); ///< log, npc_said, shown near the player
    // Voices (M13 part D, EngineVoice.cpp).
    [[nodiscard]] std::string
    voiceFile(std::string_view key) const; ///< voice/<language>/<key>.wav; empty: none
    /// Speaks `key` in the voice of `speaker` ("hero" or an NPC instance) if its take exists: the seconds the
    /// line then lasts (take + pause); nullopt: no take (subtitles only).
    std::optional<f32> speak(std::string_view speaker, std::string_view key);
    void stopVoice(std::string_view speaker); ///< empty: every voice
    [[nodiscard]] bool voicePlaying(std::string_view speaker) const;
    [[nodiscard]] std::optional<Vec3> speakerHead(std::string_view speaker) const;
    [[nodiscard]] animation::FaceAnimator* speakerFace(std::string_view speaker);
    void updateVoices(f32 seconds);
    void bindVoiceFunctions();
    struct SpokenVoice
    {
        std::string speaker;
        std::string key;
        audio::SoundId sound = 0;
        std::vector<f32> envelope; ///< loudness at 30 Hz (lip sync)
        f32 seconds = 0.0f;
    };
    std::vector<SpokenVoice> m_voices;
    f32 m_musicDuck = 1.0f; // 1 .. [audio] duck while a voice speaks
    /// "@player" (or empty): the player's feet; otherwise the position of the NPC of that instance.
    [[nodiscard]] std::optional<Vec3> targetPosition(std::string_view target) const;
    /// What the window "AI" shows (M9 part E): every NPC's state, queue, perception.
    [[nodiscard]] ui::AiPanel aiPanelData();
    /// Capsule of an animal species (data/creatures.toml), the human one otherwise.
    [[nodiscard]] physics::CharacterDesc creatureBody(std::string_view species);
    /// A figure of `set` (data/figure_sets.toml, figuren) for the NPC, stable by its name; empty if none.
    [[nodiscard]] std::string figureFromSet(std::string_view set, std::string_view npc);
    /// item_to_hand / item_from_hand of an NPC's animation: its hand item appears or goes.
    void handEvent(Creature& c, std::string_view event);
    [[nodiscard]] Creature* npcNamed(std::string_view instance) noexcept;
    void bindAiFunctions();
    void drawWaynet();
    void bindNpcFunctions();
    // Items, focus, picking up (EngineItems.cpp)
    struct WorldItem
    {
        world::VobId vob;
        const LoadedModel* model = nullptr;
        Mat4 transform{1.0f};
        AABB bounds;
    };
    struct FocusTarget
    {
        u64 id = 0;
        gameplay::FocusKind kind = gameplay::FocusKind::Item;
        std::string name;
        Vec3 point{0.0f};
    };
    struct PendingPickup
    {
        world::VobId vob;
        f32 time = 0.0f;
        bool animated = false; ///< the graph plays "pickup"
        bool taken = false;
    };
    void loadFocusSettings();
    // Mobs (EngineMobs.cpp)
    struct MobRuntime
    {
        std::string definition; ///< the Lua Mob instance (or a bare type)
        std::string type;
        std::string name;
        std::string lock;  ///< combination, empty: none
        std::string key;   ///< item that opens it
        std::string owner; ///< Npc or guild (taking from it is theft)
        bool locked = false;
        bool open = false;
        std::map<std::string, u32, std::less<>> contents;
        Quat closedRotation{1.0f, 0.0f, 0.0f, 0.0f}; ///< local rotation as loaded (doors turn from here)
        std::map<u32, std::string> occupants;        ///< slot -> who uses it ("hero" or an NPC instance)
        f32 doorAngle = 0.0f;
        f32 doorFrom = 0.0f;
        f32 doorTo = 0.0f;
        f32 doorTime = -1.0f; ///< 0..1 while swinging, -1: still
        // Switches (dungeon D3, types lever and wall_button): `open` is a lever's position.
        std::vector<std::string> targets;
        std::string action;
        bool once = false;   ///< a button that works one time
        bool hidden = false; ///< focus from close by, a loose stone until found
        bool found = false;  ///< a hidden one was used once
        bool spent = false;  ///< a once-button was pressed
        bool noPick = false; ///< dungeon D5: only the key opens it
        std::string oneWay;  ///< dungeon D5: "front"/"back", the side a door opens from
    };
    struct MobUse
    {
        enum class Phase : u8
        {
            Approach,
            Picklock,
            Enter,
            Loop,
            Leave,
        };
        world::VobId vob;
        std::string type;
        gameplay::SlotPlace place;
        Phase phase = Phase::Approach;
        f32 time = 0.0f;
        Vec3 fromFeet{0.0f};
        f32 fromYaw = 0.0f;
        f32 approachSeconds = 0.1f;
        bool picklock = false;
        std::optional<gameplay::Lockpick> lockpick;
        std::string lockpickResult;
        bool leaveRequested = false;
        bool eventFired = false;
        bool animated = false; ///< the graph plays the phase's state
        std::string state;     ///< "chest_enter" ...
        bool containerOpen = false;
        std::string recipe;  ///< anvil: the Recipe being forged
        u32 strikesLeft = 0; ///< anvil: hammer blows still to come
        f32 strikeTimer = 0.0f;
        std::string choiceMessage;
        bool handItem = false; ///< the type's item hangs at the hero's socket_hand_r
    };
    struct MobBody
    {
        physics::BodyId body;
        physics::ShapeId shape;
    };
    void loadMobTypes();
    // Magic (M12, EngineMagic.cpp).
    void bindMagicFunctions();
    // Casting (M12 part C1, Z4-Z6): the magic drawn (weapon mode 4) is a rune or scroll of the rune places.
    void toggleMagic();
    void selectRune(u32 slot); ///< Z4: keys 4-9, 0-based rune place
    [[nodiscard]] std::string runeInSlot(u32 slot) const;
    void fixedUpdateHeroMagic(gameplay::MoveInput& input, f32 seconds);
    void beginHeroCast();
    void releaseHeroCast();
    void applyHeroSpell(); ///< at the cast clip's "cast" event
    // Telekinesis (M17 part T, EngineTelekinesis.cpp): an item floats to the hero while the spell is held.
    [[nodiscard]] bool beginTelekinesis(const gameplay::SpellInfo& spell);
    void fixedUpdateTelekinesis(f32 seconds);
    void dropTelekinesis();   ///< let go: it falls
    void landTelekinesis();   ///< on the ground: an item vob again
    void finishTelekinesis(); ///< a save meanwhile: it lands at once
    void placeTelekinesisItem();
    void bindTelekinesisFunctions();
    // Event net (EngineEvents.cpp, dungeon D1)
    void bindEventFunctions();
    /// Fills the event net from the world's triggers and relays (after the mobs); warns about cycles and
    /// targets that name no vob.
    void rebuildEventNet();
    /// A trigger was entered: its action to its targets.
    void triggerTargets(const world::Vob& vob, const world::TriggerVolume& volume);
    /// An event for a vob that is no relay: doors, movers, the Mob's on_event, Lua dungeon_event.
    void deliverEvent(const world::NetEvent& event);
    // Moving parts (EngineMovers.cpp, dungeon D2)
    struct MoverRuntime
    {
        std::string name;
        world::Mover mover;
        Transform closed;          ///< local transform as loaded (the closed pose)
        world::MoverMotion motion; ///< from the model's bounds and the file
        world::MoverCourse course;
        AABB modelBounds;    ///< model space; empty (min > max) without a model
        bool blocks = false; ///< blocks waynet edges now
        u32 crushes = 0;
        std::optional<std::vector<std::pair<u32, u32>>> edges; ///< waynet edges through it, worked out once
    };
    /// After the mobs: every vob with components.mover; a rebuild (editor) keeps where they stand.
    void rebuildMovers();
    void fixedUpdateMovers(f32 seconds);
    /// Sets the mover going to open or closed (sound_move); no-op when it goes there already.
    void moveMover(u64 id, MoverRuntime& m, bool open);
    void bindMoverFunctions();
    /// Puts the mover at its course's pose: scene, drawing, collision.
    void placeMover(u64 id, const MoverRuntime& m);
    /// The local transform of vob `id` changed: its instances and its collision follow (doors, movers).
    void placeVob(u64 id, entt::entity e, const Transform& local);
    /// The waynet's blocked edges from every mover that blocks now.
    void updateMoverBlocks();
    /// An event for a mover: true if `target` is one.
    bool moverEvent(const world::NetEvent& event);
    /// Movers are written closed, not where they stand; `withState`: with where they go as
    /// components.mover.open (the editor saves the world), else as in the file (a save game keeps them in
    /// WorldState.movers).
    void storeMovers(world::WorldFile& file, bool withState) const;
    // Switches and plates (EngineSwitches.cpp, dungeon D3)
    /// A lever or wall button was used (the clip's moment): its action (a lever thrown back: the opposite) to
    /// its targets; a spent once-button only says so.
    void useSwitch(world::VobId vob, MobRuntime& m);
    struct PlateRuntime
    {
        bool pressed = false;
    };
    /// Every trigger with a plate; a rebuild keeps whether they are pressed, the next step settles it
    /// quietly.
    void rebuildPlates();
    /// Pressed while the hero, a creature or (weight any) an item is in it; a change sends to the targets.
    void fixedUpdatePlates();
    void bindSwitchFunctions();
    // Teleporters and falls (EngineTeleport.cpp, dungeon D4)
    struct TeleportRuntime
    {
        bool active = true;
        std::set<u32> inside;      ///< creatures in it (they go only when they enter)
        std::set<u64> itemsInside; ///< items in it
        std::optional<u32> effect; ///< the column of a visible one
        bool primed = false;       ///< false: the next step takes who is in it without sending them
    };
    /// Every trigger with a teleport; a rebuild keeps them on or off.
    void rebuildTeleports();
    /// The hero entered a teleporter (trigger callback): he goes at the next step (after the triggers).
    void heroEnteredTeleport(const world::Vob& vob, const world::Teleport& teleport);
    void performHeroTeleport(); ///< after the trigger update: moves him, primes the triggers
    /// Creatures and items entering teleporters; the screen fade.
    void fixedUpdateTeleports(f32 seconds);
    /// Where `teleport` puts someone in this world (the target vob's feet and yaw), nullopt if it has none.
    [[nodiscard]] std::optional<std::pair<Vec3, f32>> teleportTarget(const world::Teleport& teleport) const;
    void updateTeleportEffect(u64 id, TeleportRuntime& t);
    bool teleportEvent(const world::NetEvent& event); ///< on/off/toggle/trigger: true if it is a teleporter
    void moveWorldItem(world::VobId vob, const Vec3& at);
    void bindTeleportFunctions();
    // Monsters of the dungeon (EngineSpawns.cpp, dungeon D6)
    /// A new world (not restored): every spawn marker puts its NPCs in; then npc_spawned for each.
    void spawnFromMarkers();
    /// Puts `count` NPCs of spawn vob `e` in (from the `first`-th place of its ring); their names.
    std::vector<std::string> spawnAt(entt::entity e, u32 first, u32 count);
    /// Back into a level (a world kept in memory): nests (respawn) replace their dead.
    void refillNests();
    /// Lua npc_spawned for creature `c` of a spawn (also after restoring: its state begins anew).
    void emitSpawned(const Creature& c, bool restored);
    void bindSpawnFunctions();
    /// The markers' state as the world file starts it (active ones have spawned, none has fired).
    void resetSpawnStates();
    /// on/trigger to an inactive marker: puts its NPCs in (once); true if the target is a spawn marker.
    bool spawnEvent(const world::NetEvent& event);
    /// Markers with targets whose NPCs are all dead tell their targets (once).
    void fixedUpdateSpawns();
    /// A creature clip event the scripts act on (steal, emerge, grab ...): Lua npc_clip_event.
    void creatureScriptEvent(const Creature& c, std::string_view event);
    /// A trap's harm (a gate marked crush = "damage"): hit points off, no protection; as a blow otherwise.
    void trapHit(u32 targetId, i32 damage, std::string_view source);
    /// A spell's harm on a creature or the hero (fire bolt, area): its damage minus protection, min 5 (as
    /// R3).
    /// `burn`: it sets the target burning (decision B); `reaction`: the target staggers (not for burning).
    void spellHit(const gameplay::DamageByType& damage, u32 targetId, std::string_view caster,
                  bool burn = false, bool reaction = true);
    /// Decision B: burning for Magic.burn_seconds, Magic.burn_damage fire damage a second; water puts it out.
    void setBurning(u32 targetId, std::string_view caster);
    void fixedUpdateBurning(f32 seconds);
    /// Z6: asleep until hurt or `seconds` are over.
    bool castSleep(u32 targetId, f32 seconds, std::string_view caster, std::string_view effect = {});
    void wakeUp(u32 targetId);
    void endSleep(Creature& c); ///< the sleep's effect and pose end (the fighter is up again)
    /// Z6: `targetId` flees from the caster for `seconds` (ai: zs_fear).
    bool castFear(u32 targetId, f32 seconds, std::string_view caster, std::string_view effect = {});
    /// M12 part D: an NPC casts `spell` (its mana and circle) at `target` (creature id, ~0: the hero;
    /// nullopt: itself). Why not, as text; nullopt: it casts.
    std::optional<std::string> npcCast(Creature& c, std::string_view spell, std::optional<u32> target);
    void applyNpcSpell(Creature& c);
    /// A scroll of `spell` that `who` carries; empty: none.
    [[nodiscard]] std::string npcScrollFor(const gameplay::Character& who, std::string_view spell) const;
    void fixedUpdateNpcCast(Creature& c, f32 seconds);
    /// Z8: calls the spell's creature beside the hero for `seconds`; the one called before vanishes.
    std::optional<u32> summonForHero(const gameplay::SpellInfo& spell, f32 seconds);
    void vanish(Creature& c); ///< a summoned creature goes (effect); dead and gone for scripts
    /// Z7: the hero becomes an animal (`species`: wolf, keiler, laufvogel) - its figure, capsule, gaits and
    /// values; and back. Both happen at the start of a player step (never inside an animation or a hit).
    bool beginTransform(std::string_view species);
    void endTransform();
    /// With the figure's transition clip (<species|none>_t_transform_out, figuren #255) the shape changes at
    /// its "swap" event; without it at once. `species` empty: back to the human.
    void requestTransform(std::string_view species);
    void requestTransformBack();
    // Effects (M12 part A, EngineFx.cpp).
    [[nodiscard]] std::shared_ptr<const render::EmitterDef> effect(std::string_view name);
    void drawEffects();
    void bindFxFunctions();
    // Sound (M13 part A, EngineAudio.cpp): the mixer, data/sounds.toml, clips loaded on first use.
    void initAudio();
    void updateAudio(f64 realSeconds);
    /// Plays the sound `name` of data/sounds.toml (at `position`: in 3D); nullopt if unknown or no audio.
    std::optional<audio::SoundId> playSound(std::string_view name, std::optional<Vec3> position = {});
    std::map<std::string, u32, std::less<>> m_soundsPlayed; // per sound name (tests, diagnostics)
    /// The value of the smallest zone of `type` (world.md "Zonen") that holds `point`; nullopt: none.
    [[nodiscard]] std::optional<std::string> zoneAt(std::string_view type, const Vec3& point) const;
    /// The smallest zone of `type` holding `point` and its box volume (nested zones: the smallest wins).
    [[nodiscard]] const world::Zone* smallestZoneAt(std::string_view type, const Vec3& point,
                                                    f32* volume) const;
    /// Starts an ambience's loop (by day or night), faded in to `volume`, muffled by `muffle`.
    std::optional<audio::SoundId> startAmbienceLoop(std::string_view ambience, bool night, f32 volume,
                                                    f32 muffle);
    [[nodiscard]] bool night() const noexcept; ///< 20:00 - 06:00 (ambience, music)
    void updateAmbience(f32 seconds);
    void updateOcclusion(f32 seconds);
    // Dynamic music (M13 part C, EngineMusic.cpp).
    void initMusic();
    void updateMusic(f32 seconds);
    void bindMusicFunctions();
    void noteHeroFight(); ///< the hero hit or was hit: fight music for a while
    [[nodiscard]] audio::MusicState musicCause();
    std::optional<audio::MusicPlayer> m_music;
    audio::MusicStateFilter m_musicFilter;
    audio::MusicState m_musicCause = audio::MusicState::Std; // the enemies around, before the hysteresis
    f32 m_musicCauseTimer = 0.0f;
    f32 m_musicFightSeconds = 0.0f;
    std::string m_musicSet; // what plays (MusicChoice::id), for music_changed
    std::optional<std::string> m_musicForcedTheme;
    std::optional<audio::MusicState> m_musicForcedState;
    // Footsteps (M13 part E, EngineFootsteps.cpp).
    struct FootstepRules
    {
        std::string terrainDefault = "dirt";
        std::string model = "stone";
        std::string mob = "wood";
        f32 waterDepth = 0.05f;
        f32 slowVolume = 0.45f;
        f32 walkVolume = 0.8f;
        f32 runVolume = 1.0f;
        std::map<std::string, std::string, std::less<>> layers;  ///< splat layer -> material
        std::vector<std::pair<std::string, std::string>> models; ///< path pattern -> material, in order
    };
    void loadFootsteps();
    void loadFootstepTerrain();
    [[nodiscard]] std::string terrainLayerAt(f32 x, f32 z) const;
    [[nodiscard]] std::string footstepMaterial(const Vec3& feet) const;
    void footstep(const Vec3& feet, f32 speed);
    [[nodiscard]] bool nearListener(const Vec3& point) const;
    void bindFootstepFunctions();
    std::optional<FootstepRules> m_footsteps;
    std::vector<asset::ImageData> m_splatImages; // the terrain's splat weights on the CPU
    std::string m_lastFootstep;
    audio::AmbientDefs m_ambientDefs; // data/ambient.toml (M13 part B)
    struct Ambience
    {
        std::string name; ///< the zone's ambience now, empty: none
        bool night = false;
        std::optional<audio::SoundId> loop;
        f32 nextRandom = 0.0f;
        std::string outside; ///< in a room: the ambience outside, heard muffled
        std::optional<audio::SoundId> outsideLoop;
    };
    Ambience m_ambience;
    struct RainSound // M17 R: the rain layer over the zone's ambience
    {
        std::string name; ///< amb_rain, amb_rain_roof (indoors) or empty
        std::optional<audio::SoundId> loop;
    };
    RainSound m_rainSound;
    f32 m_windLoopVolume = 1.0f; // amb_wind after the weather's wind
    void updateRainSound();
    std::map<audio::SoundId, Vec3> m_spatialSounds; // where the 3D sounds play (occlusion)
    f32 m_occlusionTimer = 0.0f;
    void bindAudioFunctions();
    // The torch (owner decision, EngineTorch.cpp).
    [[nodiscard]] bool torchLit() const noexcept;
    void lightTorch(std::string_view item);
    void torchEvent(std::string_view event); ///< torch_take, torch_light, torch_drop (figuren's clips)
    void putTorchAway();
    void holdTorch(f32 blend); ///< the carrying pose none/a_torch_hold, looped
    void dropTorch();
    void fixedUpdateTorch(f32 seconds);
    // A timed boost from a potion (owner decision 2026-10-08: speed potion x1.3 for 120 s, EngineUse.cpp).
    struct SpeedBoost
    {
        f32 factor = 1.0f;
        f32 seconds = 0.0f; ///< left
    };
    std::optional<SpeedBoost> m_speedBoost;
    /// The movement values of this step: m_movementSettings with a running boost applied.
    [[nodiscard]] gameplay::MovementSettings boostedMovement() const;
    void fixedUpdateBoost(f32 seconds);
    void bindTorchFunctions();
    // The light spell (EngineSpellLight.cpp): an orb of plasma over the hero's left hand, a point light with
    // it.
    struct LightOrb
    {
        std::string spell; ///< the Spell instance
        gameplay::LightSpellLook look;
        std::string orbFx, haloFx, sparksFx, humSound, fadeSound;
        f32 seconds = 0.0f;   ///< left (simulation time); the fade follows
        f32 fade = 0.0f;      ///< > 0: fading out, seconds left of it
        f32 time = 0.0f;      ///< since it was cast (wobble, flicker)
        f32 shoulder = 0.0f;  ///< 0 over the hand .. 1 over the shoulder (eased)
        Vec3 position{0.0f};  ///< where it hovers
        bool holding = false; ///< the hold pose of the left arm is on (this light put it on)
        std::optional<u32> orb, halo, sparks;
        std::optional<audio::SoundId> hum;
    };
    std::optional<LightOrb> m_lightOrb;
    void castLight(const gameplay::SpellInfo& spell);
    /// Starts (or renews) the orb with `seconds` left.
    void startLight(const gameplay::SpellInfo& spell, f32 seconds);
    void stopLight(); ///< at once, without the fade (level reset, load)
    [[nodiscard]] bool heroLeftHandBusy() const;
    void fixedUpdateLight(f32 seconds);
    /// The left arm's hold pose for the orb: on (raised, held) while `want`, else lowered
    /// (EngineSpellLight.cpp).
    void updateLightHold(bool want);
    void bindLightFunctions();
    struct Torch
    {
        std::string item;
        bool lighting = false; ///< none/t_torch_light plays
        bool lit = false;
        std::optional<u32> flame; ///< the effect at socket_flame (with its light)
        f32 seconds = 0.0f;
    };
    std::optional<Torch> m_torch;
    std::map<u64, u32> m_burningItems; // dropped torches: item vob -> their flame
    // Combat (M11, EngineCombat.cpp).
    struct Combatant;
    void loadCombat();
    void loadAnimalBodies(); ///< Creatures.<species>.body (data/creatures.lua)
    /// Item.bane of every item: a broken one is an error in the log, a species no Npc has a warning.
    void checkItemBanes() const;
    /// The body a blow hits and the AI walks up to: people upright, animals by their Creatures body.
    [[nodiscard]] gameplay::SweepTarget bodyOf(const Combatant& c) const;
    /// Ground distance from `from` to `to` counted to the target's body (as between two people's middles).
    [[nodiscard]] f32 reachDistance(const Combatant& from, const Combatant& to) const;
    void bindCombatFunctions();
    void bindLootFunctions();
    void fixedUpdateCombat(f32 seconds);
    [[nodiscard]] std::optional<Combatant> combatant(u32 id);
    [[nodiscard]] std::string
    meleeWeapon(const Combatant& c) const; ///< drawn/equipped melee item, empty: fists
    [[nodiscard]] std::string fightMode(const Combatant& c) const; ///< "fist", "1h", "2h"
    [[nodiscard]] f32 reachOf(const Combatant& c) const;           ///< m beyond the bodies
    bool startFight(Combatant& c, std::string_view move, gameplay::AttackKind kind);
    void resolveHit(Combatant& attacker, Combatant& target);
    /// Creatures.<species>.grab (Kristallkrebs): at the clip event "grab" the pincer holds the hero if he
    /// stands within reach in front of it; "release" (or the holder leaving t_grab, dying, the time) lets go.
    void creatureGrab(Creature& c);
    void releaseHero(std::string_view why);
    /// Creatures.<species>.reflect: at the clip event "reflect" the share kept back hits the hero.
    void throwSpellBack(Creature& c);
    void fixedUpdateHeroHold(gameplay::MoveInput& input, f32 seconds);
    /// Creatures.<species>.splinter: a blunt blow knocks a crystal off (into its inventory, the loot).
    void splinterOnHit(Combatant& target, const gameplay::DamageByType& weapon);
    /// Creatures.<species>.weak (Kellermutter): while open, a hit coming from `from` behind it counts
    /// `factor` times; a heavy one makes it stagger (`staggered`).
    [[nodiscard]] i32 weakSpotDamage(const Combatant& target, i32 damage, const Vec3& from,
                                     bool& staggered) const;
    /// Creatures.<species>.flash (Beinhauswart): at the clip event "flash" its lantern blinds the hero if he
    /// stands within distance and looks at it - a white screen for a moment and a stagger.
    void creatureFlash(const Creature& c);
    /// Creatures.<species>.curl (Mauerkriecher): the damage through the shell while rolled up - in full when
    /// it comes from `from` within belly_degrees of the front (the soft belly), else damage_factor of it.
    [[nodiscard]] i32 curledDamage(const Combatant& target, i32 damage, std::optional<Vec3> from) const;
    /// After a hit `target` survived: true when it is rolled up (no stagger) - already, or now by a heavy
    /// hit.
    bool curlOnHit(Combatant& target, i32 damage);
    void stopForFight(Creature& c);
    /// A save game puts an NPC back knocked out (for `seconds`) or dead (M15).
    void knockOutRestored(Creature& c, f32 seconds);
    void killRestored(Creature& c);
    /// The striking parts of the attacker's weapon (socket_hand_r) or fists (both hands) in the last step's
    /// pose; none for animals, figures without the sockets, moves without a clip and with Combat.weapon_sweep
    /// off (they hit by reach and angle).
    [[nodiscard]] std::vector<gameplay::Blade> weaponBlades(const Combatant& c);
    /// The hits of one fixed step of an attack's hit window (weapon sweep or reach and angle).
    void strike(Combatant& attacker, std::span<const u32> ids);
    /// Something solid between the two points (walls, mobs) - a blow does not pass it.
    [[nodiscard]] bool blowBlocked(const Vec3& from, const Vec3& to) const;
    // Combat clips (M11, figuren #217): the graph's weapon value and the fight states.
    [[nodiscard]] i32 heroWeaponAnimation() const;
    [[nodiscard]] f32 creatureWeaponAnimation(const Creature& c) const;
    [[nodiscard]] animation::Animator* animatorOf(const Combatant& c);
    /// Plays the fighter's current move (Fighter::clip) if the figure has it; else the fighter's timeline.
    void playFight(Combatant& c);
    void playReaction(Combatant& c, std::string_view clip); ///< hit, knocked out, up again, dead
    void readCombatInput(); // K1: Gothic 1 keys, the mouse as second assignment
    void fixedUpdateHeroFight(gameplay::MoveInput& input, f32 seconds); // moves, lock (K5)
    [[nodiscard]] std::optional<u32> pickCombatTarget() const;
    [[nodiscard]] bool focusedNpcLying() const;
    // Ranged (M11 part E, EngineRanged.cpp).
    struct Projectile
    {
        Vec3 position{0.0f};
        Vec3 velocity{0.0f};
        std::string ammo;
        u32 shooter = 0; ///< creature id, ~0: the hero
        gameplay::DamageByType damage;
        f32 seconds = 0.0f;
        // A spell's projectile (M12): flies straight, no item stays; its trail and impact effects.
        std::string spell;
        u32 stages = 0;
        std::optional<u32> trail;
        std::string impact;
        std::string impactSound; ///< M13
        bool burn = false;
    };
    [[nodiscard]] std::string rangedWeapon() const; ///< the hero's equipped bow or crossbow
    [[nodiscard]] bool rangedIsCrossbow(std::string_view item) const;
    void toggleRanged();
    [[nodiscard]] std::optional<Vec3> aimPoint(u32 creatureId) const;
    Result<void> shootRanged();
    void fixedUpdateProjectiles(f32 seconds);
    void projectileHit(const Projectile& p, u32 targetId);
    void spellImpact(const Projectile& p, const Vec3& at); ///< a spell projectile ends: its impact effect
    void drawProjectiles();
    void bindRangedFunctions();
    Result<void> lootFocus(); // opens the inventory with the lying NPC's belongings
    void loadTexts();         // text/ui.<language>.toml and text/script.<language>.json (M14 part G)
    void loadVoiceLines();    // voice/lines.<language>.json: the keys of the spoken lines
    /// Key of a spoken line: dialogue "<info>_NN", else the NPC's shout "svm_<voice>_<m|f>_<occasion>_NN";
    /// empty if the voice database does not know the text.
    [[nodiscard]] std::string voiceKey(std::string_view info, std::string_view npc,
                                       std::string_view text) const;
    void rebuildMobs();
    void notice(std::string text);
    [[nodiscard]] std::string lockpickItem() const;
    [[nodiscard]] f32 lockpickBreakChance() const;
    bool playMobState(std::string_view state);
    [[nodiscard]] bool mobClipDone(const MobUse& use) const;
    void startMobPhase(MobUse& use, MobUse::Phase phase);
    void finishMobUse();
    /// item_to_hand / item_from_hand of the hero's mob clips: the mob type's item (mobs.toml `item`, the
    /// anvil's hammer) appears in or leaves his right hand.
    void mobHandEvent(std::string_view event);
    [[nodiscard]] Mat4 mobRestMatrix(world::VobId vob); ///< the mob's world matrix as at rest (slots)
    /// Bit i: slot i is used by someone other than `except` ("hero" or an NPC instance).
    [[nodiscard]] u32 busySlots(const MobRuntime& m, std::string_view except) const;
    // NPCs using mobs (EngineNpcMobs.cpp; Gothic's AI_UseMob).
    /// "LEO_<USE>_<CODE>" of the indoor zone around `point` (world.md room tags), empty outside the houses.
    [[nodiscard]] std::string houseAt(const Vec3& point) const;
    bool startNpcMob(Creature& c, std::string_view type, f32 radius, std::string_view variant);
    bool stepNpcMob(Creature& c, f32 seconds); ///< true: the command is done
    bool startLeaveNpcMob(Creature& c);
    void releaseNpcMob(Creature& c); ///< frees its slot at once (dead, gone, world change)
    void approachMob(f32 seconds);
    void fixedUpdateMobs(f32 seconds);
    void swingDoors(f32 seconds);
    /// Starts a door swinging open or shut (the hero's use, events).
    static void swingDoor(MobRuntime& m, bool open);
    // Using items, pickpocketing (EngineUse.cpp)
    struct ItemUse
    {
        std::string item;
        std::string category;
        std::string state; ///< "use_eat" ...
        f32 time = 0.0f;
        bool animated = false;
        bool applied = false;
    };
    struct PendingPickpocket
    {
        u32 creature = 0;
        f32 time = 0.0f;
        bool animated = false;
    };
    [[nodiscard]] bool heroStanding() const;
    void applyItemUse(ItemUse& use);
    void fixedUpdateItemUse(f32 seconds);
    void finishPickpocket(const PendingPickpocket& p);
    void bindUseFunctions();
    [[nodiscard]] std::vector<const script::Instance*> recipesFor(std::string_view type) const;
    void finishRecipe(MobUse& use);
    void bindMobFunctions();
    void mobInput();
    [[nodiscard]] const LoadedModel* itemModel(std::string_view instance);
    void rebuildWorldItems();
    void removeWorldItem(world::VobId id);
    void appendItemDraws(const Frustum& volume, bool shadow, u32 cascade);
    [[nodiscard]] std::string focusName(gameplay::FocusKind kind, u64 id) const;
    void takeItem(world::VobId id);
    void fixedUpdateInteraction(f32 seconds);
    void bindHeroFunctions();
    [[nodiscard]] gameplay::ItemLookup itemLookup() const;
    [[nodiscard]] i32 xpForLevel(i32 level);
    void creaturesUi();
    void aiUi();           // window "AI" (M9 part E)
    void grassUi();        // window "Grass" (M17 G3)
    void drawGrassTiles(); // overlay: the grass tiles' borders and tufts
    void loadGrassOverlay();
    void collectGrassMakers(); // figures and lying items near the camera: the grass makes way
    void drawAiSenses();       // overlay: the selected NPC's sight cone and hearing
    [[nodiscard]] Creature* creature(u32 id) noexcept;
    [[nodiscard]] const Creature* creature(u32 id) const noexcept;
    [[nodiscard]] Result<void> rebuildPlayerFigure(const asset::FigureManifest& manifest);
    void refreshOutfitChoices();
    [[nodiscard]] Result<void> attachModel(std::string_view socket, const LoadedModel* model,
                                           std::unique_ptr<LoadedModel> owned);
    [[nodiscard]] f32 climbDuration(gameplay::LedgeClass ledge) const;
    [[nodiscard]] Vec3 climbPosition() const;
    void drawPlayerDebug();
    [[nodiscard]] Vec3 triggerProbePosition() const;
    /// Models no instance uses any more (after a level change) go, with their geometry and textures.
    void releaseUnusedModels();
    /// Render instances and lights for the vobs in m_scene (mesh and light vobs).
    [[nodiscard]] Result<void> instantiateScene();
    /// Splat layers and holes of the loaded terrain; layers that fail to load are a warning (slope
    /// colours instead), holes always apply.
    /// `painted`: the splat maps from m_splatImages (the editor painted them) instead of their files.
    void loadTerrainSurface(const world::TerrainRef& ref, bool painted = false);
    /// Puts the camera on the start point (--start or the lowest id); no start point and no --start
    /// keeps the overview camera, an unknown name is an error.
    [[nodiscard]] Result<void> applyStartPoint(std::string_view name);
    void addWorldDebugOverlay();
    [[nodiscard]] Result<void> initAssets();
    /// VFS path for a --scene/--view-mesh argument (mounting the folder of a disk file under local/).
    [[nodiscard]] Result<std::string> resolveAssetArgument(const fs::Path& argument);
    /// Loads models (meshes and their images) through the asset manager in one batch and uploads
    /// them; models already loaded are kept.
    [[nodiscard]] Result<void> loadModels(const std::vector<std::string>& paths);
    void requestImages(LoadedModel& model, std::vector<std::string>* imagePaths);
    [[nodiscard]] Result<void> uploadModel(LoadedModel& model);
    void refreshReloadedModels();
    [[nodiscard]] Result<void> addGround(f32 size, const Vec3& color, f32 height);
    void addInstance(const LoadedModel& model, const Mat4& transform, bool sizeCullable = true,
                     world::VobId vob = {});
    void setViewpoint(const SceneViewpoint& viewpoint);
    void updateBenchmark(f64 realSeconds);
    void saveScreenshot(u32 width, u32 height, const fs::Path& file);
    void initEnvironment();
    /// Light, fog and sky from the day cycle at the current game time.
    void updateEnvironment();
    void renderScene(u32 width, u32 height);
    void updateGrading(const render::Grading& timeOfDay);
    void updateWeather();
    void thunder(const world::Lightning& flash);
    void updateRainMap();
    // Grass fields (M17 G1, EngineGrass.cpp).
    void applyGrassSetting();
    void resetGrassWorld(); ///< layers and paths of the loaded world
    void updateGrass();     ///< the ring around the camera, uploads (before the passes)
    void drawGrass();
    /// M17 windows F2: places the probes when the world changed (after its collision), draws the due faces
    /// (one a frame; at a new world the nearest probes at once) and hands the finished ones to the lighting.
    void updateReflectionProbes(const render::ShadowFrame* shadows);
    void placeReflectionProbes();
    void drawProbeFace(const render::ProbeFace& face);
    /// M17 windows F3 (high, a world with glass): copies the finished scene for the next frame's glass.
    void captureScreenHistory(u32 width, u32 height);
    /// The sky (background pass) for `camera` into the bound target.
    void drawBackground(const render::Camera& camera);
    void drawGrassShadow(const render::Cascade& cascade);
    [[nodiscard]] render::GrassFrame grassFrame() const;
    void drawRain(u32 width, u32 height);
    void rebuildWaterSurfaces();
    void drawWater();
    void cullInstances(const Frustum& view); // fills m_drawItems (multi-draw) or draws them right away
    /// Finds the rooms holding each instance when needed and which rooms are far this frame
    /// (indoor_cull_distance).
    void updateRoomCulling(bool cameraInside);
    /// True if this frame leaves the instance out: furniture of rooms all beyond indoor_cull_distance.
    [[nodiscard]] bool hiddenInRoom(const SceneInstance& instance) const noexcept;
    void updateUnderwater();
    void drawScene(u32 width, u32 height);
    void updateCullGrid(); ///< the instances' culling grid anew when they changed
    void addDebugOverlay(u32 width, u32 height);
    /// `allowMouse` / `allowKeyboard` false while the debug UI uses them.
    void updateDebugCamera(f64 realSeconds, bool allowMouse, bool allowKeyboard);
    // Fly mode, start view, notices (EngineView.cpp)
    void applyStartView();
    /// Records a load phase that began at `startSeconds` (platform::nowSeconds) and ends now.
    void addLoadPhase(std::string name, f64 startSeconds);
    /// The figure share of the last world_loaded as load phases "figures: ..." (m_figureLoadTimes).
    void addFigureLoadPhases();
    void copyViewToClipboard();
    void showNotice(std::string text, f64 seconds);
    [[nodiscard]] bool noticeVisible() const noexcept;
    void drawNotice(u32 height);
    void runDebugUi(f64 realSeconds);
    // Game UI (EngineUi.cpp, M14)
    void initGameUi();
    /// UI input to the top screen, UI sounds; reloads changed UI files (hot reload).
    void updateGameUi(f64 realSeconds, bool allowMouse, bool allowKeyboard);
    void reloadGameUiIfChanged(f64 realSeconds);
    /// Opens and closes the game screens with the engine's state: dialogue, document, mob choice,
    /// lockpicking.
    void syncGameScreens();
    [[nodiscard]] ui::HudModel buildHudModel(Vec2 pixels) const;
    [[nodiscard]] bool heroHasMagic() const;
    void bindUiFunctions();
    void bindSaveFunctions();
    /// The world file as it is on disk (cached): what a world's delta is taken against.
    [[nodiscard]] Result<world::WorldFile> worldBase(const std::string& path);
    [[nodiscard]] Result<save::WorldState> captureCurrentWorld();
    [[nodiscard]] Result<void> restoreWorldState(const save::WorldState& state);
    /// Loads a world from its file with the state's delta (scripts hear world_loaded(world, true)) and puts
    /// its items, mobs, NPCs and triggers back; `start` empty: the player stays where the caller puts him.
    [[nodiscard]] Result<void> loadWorldState(const save::WorldState& state, std::string_view start);
    // Item screens (EngineUiItems.cpp, M14 part D)
    void syncItemScreens();
    [[nodiscard]] ui::ItemScreenView itemScreenView(ui::ItemScreenMode mode);
    [[nodiscard]] std::vector<std::string> itemDetails(std::string_view item) const;
    void useInventoryItem(const std::string& item);
    void transferItem(ui::ItemScreenMode mode, bool fromOther, const std::string& item, u32 count);
    [[nodiscard]] std::optional<ui::CellFrame> itemCellFrame(std::string_view item, const LoadedModel& model);
    [[nodiscard]] std::optional<ui::PreviewImage> itemPreview(const std::string& item, bool large,
                                                              bool spinning);
    void advanceItemSpin(f32 seconds);
    // Character, diary and map screens (EngineUiJournal.cpp, M14 part E)
    [[nodiscard]] ui::StatusView statusView();
    [[nodiscard]] ui::DiaryView diaryView() const;
    /// The first map item the hero carries: its name and picture (Lua Item field `map`).
    [[nodiscard]] std::optional<std::pair<std::string, std::string>> heroMapItem() const;
    void syncJournalScreens();
    void journalKeys();
    void openMapOfHero();
    void bindJournalFunctions();
    void drawGameUi(u32 width, u32 height);
    void reloadGameUi();
    // Main menu, pause menu, options, loading screen (EngineMenu.cpp, M14 part F)
    void startMainMenu();
    void beginLoading(std::string world, std::string start, std::string title, bool menu);
    void updateLoading(f64 realSeconds);
    void updateMenu(f64 realSeconds);
    void updateMenuFlight(f64 realSeconds);
    void openMenu(bool inGame);
    void runMenuCommand();
    void bindSaveSlotFunctions();
    [[nodiscard]] save::SaveMeta saveMeta(std::string_view slot) const;
    [[nodiscard]] u64 contentStamp() const;
    void requestSave(std::string slot);
    void finishPendingSave();
    void captureThumbnail(u32 width, u32 height);
    [[nodiscard]] Result<void> applyLoadedSave(const save::SaveFile& file);
    [[nodiscard]] bool anySave() const;
    [[nodiscard]] const std::vector<save::SlotInfo>& saveSlots() const;
    void openSaveScreen(bool saving);
    [[nodiscard]] const save::SlotInfo* slotOfRow(usize row, bool saving) const;
    void showSlotThumbnail(usize row, bool saving);
    void runSaveCommand(const std::string& command);
    void autosave();
    void updatePlayTime(f64 realSeconds);
    void saveKeys();
    void openOptions();
    [[nodiscard]] std::vector<ui::OptionPage> optionPages() const;
    [[nodiscard]] ui::OptionValue optionValue(const ui::OptionDef& option) const;
    void setOption(const ui::OptionDef& option, const ui::OptionValue& value);
    void applySetting(std::string_view key);
    [[nodiscard]] std::string bindingText(const ui::OptionDef& option) const;
    std::string assignBinding(const ui::OptionDef& option, platform::Key key);
    void saveUserSettings();

    EngineConfig m_config;
    // Assets: the manager is destroyed before the VFS it reads from (member order).
    asset::Vfs m_vfs;
    std::unique_ptr<asset::AssetManager> m_assets;
    std::unique_ptr<JobSystem> m_jobs; // [jobs] threads (perf.md part C); created in init()
    std::unique_ptr<platform::Window> m_window;
    std::unique_ptr<platform::GlContext> m_glContext; // must outlive m_device
    std::unique_ptr<render::Device> m_device;
    /// Shared vertex/index storage of all models (outlives them: reset after the models).
    std::unique_ptr<render::GeometryArena> m_geometry;
    std::unique_ptr<render::ShaderLibrary> m_shaders; // destroyed before the device
    render::rhi::Pipeline m_backgroundPipeline;
    render::rhi::ShaderProgram* m_backgroundProgram = nullptr;
    render::SceneTarget m_sceneTarget; // linear HDR scene, tonemapped by m_post
    render::PostProcess m_post;
    render::PostSettings m_postSettings;
    render::Bloom m_bloom;                 // M17 P1
    render::BloomSettings m_bloomSettings; // enabled from [render] bloom, the rest from the time of day
    render::PassTimes m_passTimes;         // GPU time per pass (M17)
    std::vector<LoadPhase> m_loadPhases;   // load times (M17 perf)
    /// Where the time of building figures goes (plan M17 cooked figures, part A): wall-clock milliseconds
    /// summed over the figures built since the last reset; world_loaded adds them as load phases.
    struct FigureLoadTimes
    {
        f64 parts = 0.0;    // figure parts (SkinnedModelData, .g7skin or glTF) loaded, waited for
        f64 sets = 0.0;     // clip sets (AnimationSetData, .g7anim or glTF) loaded, waited for
        f64 assemble = 0.0; // asset::assembleFigure
        f64 images = 0.0;   // textures loaded and waited for
        f64 upload = 0.0;   // skinned mesh and materials on the GPU
        f64 total = 0.0;    // whole loadAnimatedFigure
        u32 figures = 0;
    };
    FigureLoadTimes m_figureLoadTimes;
    f64 m_startSeconds = 0.0;     // platform::nowSeconds() at init
    bool m_modelsSettled = false; // the first time no asset load was pending (load phase)
    render::Grading m_grading;    // M17 P2: current colour grading (fades between zones)
    bool m_gradingStarted = false;
    static constexpr f32 kGradingFadeSeconds = 1.5f;
    render::DebugDraw m_debugDraw;
    render::DebugDrawRenderer m_debugRenderer;
    bool m_debugOverlay = false;
    ui::DebugUi m_debugUi; // invalid without rendering
    bool m_debugUiVisible = false;
    bool m_debugUiFrame = false;             // an ImGui frame was begun this frame and awaits rendering
    ui::Canvas m_canvas;                     // game UI drawing (M14)
    std::optional<ui::UiResources> m_gameUi; // style, texts, fonts, frames; empty if they failed to load
    ui::ScreenStack m_screens;
    ui::Hud m_hud;
    ui::MessageQueue m_messages;
    ui::SubtitleQueue m_subtitles;
    // Inventory cells (M14 part D): views, cell frames per item, the picture atlases.
    std::optional<ui::InventoryViews> m_inventoryViews;
    bool m_inventoryViewsLoaded = false;
    std::map<std::string, std::optional<ui::CellFrame>, std::less<>> m_cellFrames;
    std::optional<ui::ItemPreviews> m_cellPreviews;
    std::optional<ui::ItemPreviews> m_bigPreview;
    std::map<std::string, u32, std::less<>> m_previewTiles;
    std::set<std::string, std::less<>> m_previewDrawn;
    f32 m_spinAngle = 0.0f;
    // Character sheet and map (M14 part E).
    bool m_statusOpen = false;
    struct MapRequest
    {
        std::string title;
        std::string image; ///< VFS path
    };
    std::optional<MapRequest> m_map;
    std::optional<render::rhi::Texture> m_mapTexture;
    std::string m_mapTexturePath;
    Vec2 m_mapSize{1.0f};
    ui::NavRepeat m_navRepeat;
    // Main menu and loading (M14 part F).
    struct LoadJob
    {
        std::string world;
        std::string start;
        std::string title;
        bool menu = false; ///< the menu world (else a new game)
        u32 frames = 0;
        bool requested = false;
        bool loaded = false;
        usize pending = 0; ///< asset loads open right after the world was loaded
        f64 seconds = 0.0;
        f32 progress = 0.0f;
        std::shared_ptr<save::SaveFile> save; ///< loading a save game (M15 part D) instead of a world
    };
    std::optional<LoadJob> m_loadJob;
    f64 m_playSeconds = 0.0;          ///< real time played (save meta data)
    f64 m_lastSavedPlaySeconds = 0.0; ///< m_playSeconds at the last save or load (S5)
    std::vector<u8> m_thumbnailPng;   ///< the last scene captured for a save (PNG 320x180)
    bool m_thumbnailRequested = false;
    std::optional<std::string> m_pendingSave; ///< written after the next frame's thumbnail
    f64 m_autosaveWait = 0.0;                 ///< > 0: an autosave waits for a moment it is allowed in
    mutable std::vector<save::SlotInfo> m_slots;
    mutable bool m_slotsDirty = true;
    std::optional<render::rhi::Texture> m_slotThumbnail; ///< of the slot selected in the save screen
    std::string m_slotThumbnailOf;
    std::string m_saveScreenMessage;
    bool m_menuMode = false;
    std::map<std::string, std::shared_ptr<const world::WorldFile>> m_worldBases; ///< by lower-case path
    bool m_restoringWorld = false; ///< loadWorld from a game state: world_loaded(world, true)
    MenuFlight m_menuFlight;
    f32 m_menuFlightTime = 0.0f;
    usize m_optionsTab = 0;     ///< the options open on this tab (Lua menu_open)
    std::string m_menuCommand;  ///< chosen in a menu, run after the screens' update
    bool m_crashNotice = false; ///< new crash reports found at the start: the main menu offers to open them
    std::set<std::string> m_changedSettings; ///< option keys changed since the last save
    f64 m_gameUiReloadTimer = 0.0;
    std::string m_gameUiStamp;        // disk paths and times of the UI files (hot reload)
    f64 m_frameSeconds = 0.0;         // real duration of the last frame
    f64 m_smoothedFrameSeconds = 0.0; // for the overlay's FPS display
    // Scene: --view-mesh (one model) or --scene (test scene); models are shared by instances.
    world::Scene m_scene;       // world vobs (--world, --scene); render instances are built from it
    world::GameTime m_gameTime; // global: runs across level changes (save game: save.md)
    world::DayCycle m_dayCycle = world::DayCycle::fallback();
    world::Weather m_weather = world::Weather::fallback(); // M17 E1: data/weather.toml
    render::RainRenderer m_rain;                           // M17 R
    render::ScreenHistory m_screenHistory;                 // M17 windows F3 (high)
    render::ReflectionProbes m_probes;                     // M17 windows F2 (medium, high)
    bool m_probesDirty = true;                             // place them anew (world loaded or changed)
    bool m_probesFresh = false;                            // just placed: the nearest are drawn at once
    bool m_probeGlass = false;                             // the world has window glass (else no probes)
    f32 m_probeHour = -1.0f;                     // game hour of the last full redraw (every 10 minutes anew)
    Vec4 m_probeSky{0.0f};                       // sky and sun of the last full redraw (weather changes)
    u32 m_probeFacesDrawn = 0;                   // faces drawn the last frame
    std::vector<render::ProbeFace> m_probeFaces; // per frame, reused
    render::LightList m_probeLights;             // none: the faces get sun and sky only
    std::vector<render::MeshDrawItem> m_rainItems;                   // the rain map's occluders
    render::RainQuality m_rainQuality = render::RainQuality::Medium; // [render] rain_quality
    f32 m_fogStart = 30.0f; ///< [render] fog_start (or the debug panel) for worlds with sky
    render::WindowReflections m_windowReflections =
        render::WindowReflections::Medium; // [render] window_reflections
    render::GrassRenderer m_grass;         // M17 G1
    render::GrassRing m_grassRing;
    render::GrassQuality m_grassQuality = render::GrassQuality::Medium; // [render] grass (auto resolved)
    std::vector<render::GrassLayer> m_grassLayers;                      // per terrain layer of the world
    std::vector<std::pair<Vec3, Vec3>> m_grassPaths; // the waynet's edges: no grass on them
    std::vector<u32> m_grassBuilt;                   // slots built this frame
    asset::ImageData m_grassMask;                    // terrain.grass_mask (empty: none; M17 G2)
    asset::ImageData m_grassOverlay;                 // the editor's overlay (empty: none; M17 G3)
    bool m_grassOverlayTried = false;                // looked for the overlay file of this world
    bool m_grassTileBorders = true;                  // window "Grass": tile borders in the overlay (F2)
    f64 m_grassBuildPeak = 0.0;                      // window "Grass": slowest frame of tile building (ms)
    std::vector<Vec4> m_grassBenders;                // figures the grass bends away from (this frame)
    std::vector<Vec4> m_grassShorteners;             // lying items the grass is cut short around
    std::vector<Vec3> m_grassPoints;                 // scratch
    std::vector<AABB> m_grassSolids;                 // bounds of what stands in the world (rays under them)
    bool m_grassDirty = true;                        // the ring anew (world, physics, splat, quality)
    bool m_grassSplatTried = false;
    u32 m_grassDrawn = 0;
    bool m_weatherVisible = true; // [render] weather
    f64 m_rainTime = 0.0;
    bool m_windEnabled = true;               // [render] wind (M17 W)
    f64 m_windTime = 0.0;                    // real seconds, wrapped; moves the sway and the gusts
    world::LightningStorm m_storm;           // M17 G
    std::optional<world::Lightning> m_flash; // the last flash
    f64 m_stormClock = 0.0;                  // simulation seconds (flash times)
    u32 m_flashCount = 0;
    f32 m_lastThunderDelay = 0.0f;
    static constexpr f32 kBoltDistance =
        1800.0f; // flashes nearer than this show their bolt in the sky // moves the drops (real seconds)
    u32 m_rainDrawn = 0;                   // streaks drawn last frame
    render::DistortionTarget m_distortion; // M17 V
    std::vector<render::ParticleInstance> m_distortParticles;
    u32 m_distortionDrawn = 0;
    bool m_spellDistortion = true; // [render] spell_distortion
    f32 m_wobbleSeconds = 0.0f;    // left of the wobble (decision 12)
    void drawDistortion();
    render::Sky m_sky;
    f32 m_fogBaseDensity = 0.0f;     // [render] fog_density; the curves scale it
    bool m_sunEnabled = true;        // debug: sun and moon light off
    world::TriggerSystem m_triggers; // fed with the camera until the player exists (M5)
    world::EventNet m_events;        // dungeon D1: triggers -> relays -> doors, Lua
    std::string m_worldPath;
    world::WorldFile m_worldFile; // the loaded world without its vobs (terrain, waynet ... for capturing)
    std::map<std::string, save::WorldState>
        m_leftWorlds; // left worlds as they were, by lower-case path (M15 C)
    struct PendingWorldChange
    {
        std::string world;
        std::string start;
        std::optional<Vec3> fall; ///< dungeon D4: arrives falling with this velocity, unhurt
    };
    std::optional<PendingWorldChange> m_pendingWorldChange;
    /// A level change into the hero's own world: he goes to the start point, nothing is reloaded or saved.
    void moveToStartInWorld(const PendingWorldChange& change);
    std::vector<EngineTool*> m_tools;
    world::Heightfield m_heightfield;  // terrain heights (empty without terrain)
    render::TerrainRenderer m_terrain; // pipelines reference ShaderLibrary programs
    bool m_hasTerrain = false;
    std::map<std::string, std::unique_ptr<LoadedModel>, std::less<>> m_models; // by VFS path
    std::unique_ptr<LoadedModel> m_groundModel;
    render::WaterRenderer m_waterRenderer;                              // M17 W1
    render::WaterStyles m_waterStyles;                                  // data/water.toml
    std::vector<render::WaterSurface> m_waterSurfaces;                  // one per water body
    render::WaterQuality m_waterQuality = render::WaterQuality::Medium; // [render] water_quality
    f64 m_waterTime = 0.0;                                              // moves the waves (real seconds)
    u32 m_waterDrawn = 0;                                               // surfaces drawn last frame
    render::Ssao m_ssao;                                                // M17 P3
    render::SsaoSettings m_ssaoSettings;
    bool m_ssaoEnabled = false; // [render] ssao (owner decision 8: off by default)
    world::WaterBodies m_water;
    std::vector<SceneInstance> m_instances;
    std::string m_sceneName;
    AABB m_sceneBounds{Vec3(1.0f), Vec3(-1.0f)}; // empty until the first non-ground instance
    std::vector<SceneViewpoint> m_viewpoints;
    u32 m_visibleInstances = 0;
    u32 m_culledFar = 0;
    u32 m_culledFarView = 0; // drawn beyond view_distance (far view, lowest LOD)
    u32 m_culledSmall = 0;
    render::CullSettings m_cullSettings;
    render::CullSettings m_frameCull; // this frame's: m_cullSettings, indoors with indoor_view_distance (E2)
    f32 m_indoorViewDistance = 30.0f; // [render] indoor_view_distance, 0 = off
    f32 m_indoorShadowDistance = 12.0f;      // [render] indoor_shadow_distance
    f32 m_indoorCullDistance = 12.0f;        // [render] indoor_cull_distance, 0 = off
    std::vector<u32> m_instanceRooms;        // SceneInstance::roomFirst/roomCount: indices into indoorRooms()
    u64 m_instanceRoomsGeneration = ~u64{0}; // indoorRooms() generation they were found for
    bool m_cullRooms = false;                // this frame: furniture of far rooms is left out
    std::vector<u8> m_roomFar; // this frame: per indoorRooms() box, 1 = beyond indoor_cull_distance
    u32 m_culledIndoor = 0;
    u32 m_culledIndoorShadow = 0;
    render::CullSettings m_frameShadowCull; // this frame's shadow casters (indoors nearer still)
    render::LodSettings m_lodSettings;
    std::array<u32, 3> m_lodCounts{}; // instances drawn per level of detail in the last main pass
    render::CullGrid m_cullGrid;      // over m_instances; rebuilt when instances change
    render::CullGrid m_farCullGrid;   // the big instances only (far view), index into m_farInstances
    std::vector<u32> m_farInstances;  // far grid index -> m_instances index
    std::vector<u32> m_farCandidates; // scratch of the far grid query
    bool m_cullGridDirty = true;
    physics::PhysicsWorld m_physics;
    // Player (M5): character, movement and camera. Drawn feet at the last two fixed steps for interpolation.
    physics::CharacterController m_player;
    gameplay::PlayerMovement m_movement;
    gameplay::ThirdPersonCamera m_playerCamera;
    f32 m_indoorBlend = 0.0f;
    f32 m_combatBlend = 0.0f; // 0 .. 1: weapon drawn and an enemy locked (M11, K5) // 0 outside .. 1 inside
                              // (a roof above the hero): the camera's indoor profile
    gameplay::MovementSettings m_movementSettings;
    asset::Handle<gameplay::MovementSettings> m_movementData; // data/movement.toml, hot reload
    u32 m_movementVersion = 0;
    gameplay::MoveInput m_playerInput; // keys of this frame + mouse gathered since the last step
    f32 m_playerPitchPixels = 0.0f;    // mouse up/down since the last camera update
    std::optional<gameplay::MoveInput> m_playerInputOverride;
    bool m_overrideJumped = false;              // jump of the override already used (edge)
    std::optional<gameplay::ClimbPath> m_climb; // climbing a ledge
    f32 m_climbSeconds = 0.0f;
    f32 m_jumpCooldown = 0.0f; // s until the next jump (after landing)
    f32 m_lastFallDamage = 0.0f;
    std::optional<PlayerLanding> m_lastLanding;
    std::optional<fs::Path> m_screenshotRequest;
    std::optional<save::GameState> m_playSnapshot; ///< play-in-editor: the game before it started (M16 E)
    std::vector<asset::MountId> m_scriptMounts;    ///< the script folders (writeScript rescans them)
    gameplay::Swimmer m_swimmer;
    f32 m_drownDamage = 0.0f;
    f32 m_drownLogged = 0.0f; // damage already reported in the log (whole points)
    Vec3 m_playerFeetBefore{0.0f};
    Vec3 m_playerFeet{0.0f};
    f32 m_playerYawBefore = 0.0f;
    bool m_flyMode = false;                             // debug_fly: free camera while the player waits
    bool m_playerMouse = false;                         // relative mouse captured for the player camera
    const LoadedModel* m_playerModel = nullptr;         // static placeholder when no animated figure loads
    std::unique_ptr<PlayerFigure> m_figure;             // animated hero (M6)
    std::vector<std::unique_ptr<Creature>> m_creatures; // animals (M6 D3, until M9)
    struct GhostFigureState;                            // the editor's routine ghost (EngineCreatures.cpp)
    std::unique_ptr<GhostFigureState> m_ghostFigure;
    u32 m_nextCreatureId = 1;
    std::string m_creatureSpecies = "wolf";                   // debug UI choice
    std::unique_ptr<script::ScriptVm> m_scripts;              // Lua of the game session (M7)
    std::vector<std::unique_ptr<LoadedModel>> m_scriptModels; // placeholders of inserted items
    std::unique_ptr<gameplay::Character> m_hero;              // M8: kept over script reloads
    u32 m_insertedItems = 0;
    ai::Waynet m_waynet;               // of the loaded world (M9)
    std::vector<u32> m_freepointUsers; // creature id per freepoint, 0: free (M9 part B)
    // Perception (M9 part C)
    struct Noise
    {
        Vec3 at{0.0f};
        f32 radius = 0.0f;
        std::string kind;
        f64 time = 0.0;
    };
    std::vector<Noise> m_noises; // of the last two seconds
    struct PerceptionSettings
    {
        f32 sight = 25.0f;
        f32 angle = 100.0f;
        f32 sneakFactor = 0.5f;
        f32 nightFactor = 0.6f;
        f32 nearDistance = 20.0f; ///< below: 5 Hz, above: 1 Hz
        f32 forgetSeconds = 10.0f;
        f32 roomDistance = 8.0f; ///< an owner this near notices the player in the room without seeing him
        std::vector<std::pair<std::string, f32>> noises; ///< kind -> radius
    } m_perception;
    u8 m_weaponMode = 0;
    std::string m_weaponDrawn; // Item instance of the melee weapon being drawn
    bool m_drawWeaponRequested = false;
    f32 m_runNoiseTimer = 0.0f;
    u64 m_routineMinute = ~0ull;            // the game minute routines were last checked
    f32 m_simulationDistance = 80.0f;       // [ai] simulation_distance: AI LOD
    u32 m_simulationLimit = 32;             // [ai] max_simulated: the nearest this many (0: no limit)
    std::vector<usize> m_animatedCreatures; // this step's creatures to animate (indices into m_creatures)
    std::vector<Creature*> m_poseCreatures; // this frame's figures whose pose prepareCreaturePoses computes
    // Dialogue (M10 part A)
    struct DialogLine
    {
        std::string speaker; ///< NPC instance or "hero"
        std::string name;    ///< shown: "Torwache", "Held"
        std::string text;
        std::string key; ///< "<info>_<nn>": translation and voice files later
        f32 seconds = 1.5f;
    };
    struct DialogOption
    {
        std::string text;
        std::string info;           ///< an Info of the menu
        script::FunctionRef choice; ///< an answer of the running Info
        bool end = false;           ///< "Ende"
    };
    struct Dialog
    {
        u32 npc = 0;
        std::string npcName;
        std::string info; ///< running
        u32 lineNumber = 0;
        std::deque<DialogLine> lines;
        f32 lineTime = 0.0f;
        bool linePresented = false;        ///< the front line's gesture and mouth started
        std::vector<DialogOption> choices; ///< answers added by the running Info
        std::vector<DialogOption> menu;    ///< shown when no line is said
        i32 selected = 0;
        bool endRequested = false;
        bool tradeRequested = false; ///< after the lines: the trade screen
    };
    std::optional<Dialog> m_dialog;
    struct Trade
    {
        u32 npc = 0;
    };
    std::optional<Trade> m_trade;
    bool m_diaryOpen = false; // window "Tagebuch" (action log)
    struct TradeSettings
    {
        std::string currency = "it_gulden"; ///< owner decision E6
        f32 sellFactor = 1.0f;              ///< the trader sells at the full value
        f32 buyFactor = 0.5f;               ///< and buys at half of it
    } m_tradeSettings;
    struct DialogPresentation
    {
        f32 side = 0.55f;
        f32 height = 1.62f;
        f32 back = 0.9f;
        f32 look = 1.55f;
        f32 blend = 0.25f;
        std::vector<std::string> gestures;
        std::vector<std::string> headGestures;
        std::vector<std::string> keep;
    } m_dialogPresentation;
    bool m_dialogCamera = false; // the camera follows the dialogue (blended from where it was)
    usize m_presentedLines = 0;  // lines of this dialogue presented (gesture, mouth)
    std::string m_aiFilter;      // window "AI"
    u32 m_aiSelected = 0;
    std::optional<Config> m_creatureBodies; // data/creatures.toml, read on first use (M9 part D)
    std::optional<Config> m_figureSets;     // data/figure_sets.toml (figuren), read on first use
    std::vector<WorldItem> m_worldItems;
    std::unordered_map<std::string, const LoadedModel*> m_itemModels; // by Item instance; models in m_models
                                                                      // or m_scriptModels (placeholders)
    std::unordered_map<std::string, Mat4> m_itemRest; // by Item instance: how its model lies on the ground
    gameplay::FocusSettings m_focusSettings;
    std::vector<gameplay::FocusCandidate> m_focusCandidates; // per frame, reused
    std::optional<FocusTarget> m_focus;
    std::optional<PendingPickup> m_pickup;
    bool m_pickupEvent = false; // the figure's "pickup" event fired
    bool m_inventoryOpen = false;
    std::string m_inventoryMessage;
    gameplay::MobTypes m_mobTypes;
    gameplay::CombatSettings m_combat; // data/combat.lua (M11)
    gameplay::Fighter m_heroFighter;
    std::map<std::string, gameplay::BodyShape, std::less<>> m_animalBodies; // by species (M11)
    struct CurlRule
    {
        f32 share = 0.25f;        ///< a hit of this share of hp_max or more rolls it up
        f32 seconds = 4.0f;       ///< it stays rolled up this long
        f32 damageFactor = 0.25f; ///< damage through the shell meanwhile
        f32 bellyDegrees = 0.0f;  ///< hits from within this angle of its front reach the soft belly (full)
    };
    std::map<std::string, CurlRule, std::less<>> m_curlRules; // Creatures.<species>.curl (dungeon D6)
    std::set<std::string, std::less<>> m_sidewaysSpecies; // Creatures.<species>.move_axis = "x" (dungeon D6)
    struct GlowRule
    {
        std::string socket = "socket_glow"; ///< where the light sits
        Vec3 colour{1.0f};
        f32 radius = 4.0f;
        f32 intensity = 1.0f;
        bool holding = false; ///< only while it holds something (npc_hold: the Beinhauswart's lantern)
    };
    std::map<std::string, GlowRule, std::less<>> m_glowRules; // Creatures.<species>.glow (dungeon monsters)
    struct GrabRule
    {
        f32 chance = 0.0f;  ///< share of its attacks that are a grab (t_grab)
        f32 seconds = 2.5f; ///< it holds at most this long
        f32 reach = 2.0f;   ///< metres from its middle to the hero at the event "grab"
    };
    std::map<std::string, GrabRule, std::less<>> m_grabRules; // Creatures.<species>.grab (Kristallkrebs)
    std::map<std::string, f32, std::less<>> m_reflectShares;  // Creatures.<species>.reflect.share
    struct SplinterRule
    {
        std::string item; ///< the loot a blunt blow knocks off
        i32 max = 3;
    };
    std::map<std::string, SplinterRule, std::less<>> m_splinterRules; // Creatures.<species>.splinter
    struct HeroHold
    {
        u32 by = 0;         ///< the creature holding the hero
        f32 seconds = 0.0f; ///< left at most
    };
    std::optional<HeroHold> m_heroHeld; // held fast by a pincer: the hero cannot walk (not saved)
    struct WeakSpot
    {
        f32 degrees = 60.0f;      ///< around straight behind it
        f32 factor = 2.0f;        ///< damage there while open
        f32 staggerShare = 0.05f; ///< a hit there of this share of hp_max or more: t_stagger
    };
    std::map<std::string, WeakSpot, std::less<>> m_weakSpots; // Creatures.<species>.weak (Kellermutter)
    struct SideSwing
    {
        f32 chance = 0.0f; ///< share of its attacks that sweep in from the side (t_scythe_l/r)
        f32 hitDegrees =
            100.0f; ///< such a sweep hits within this angle of its front (others: Combat.hit_angle)
    };
    std::map<std::string, SideSwing, std::less<>>
        m_sideSwings; // Creatures.<species>.side_swing (Kellermutter)
    struct FlashRule
    {
        f32 distance = 7.0f; ///< m in front of it
        f32 degrees = 60.0f; ///< the hero looks at it within this angle
        f32 seconds = 1.5f;  ///< the screen stays bright this long (fading)
        Vec3 colour{1.0f};   ///< of the light
    };
    std::map<std::string, FlashRule, std::less<>> m_flashRules; // Creatures.<species>.flash (Beinhauswart)
    std::map<std::string, f32, std::less<>> m_snapAbove; // Creatures.<species>.snap.above (Brunnenmolch)
    gameplay::Swing m_heroSwing;
    gameplay::Knockback m_heroKnockback;
    std::string m_heroFightState; // the graph state of the hero's move (clip-timed), empty: timeline
    struct CombatRequest
    {
        std::string move; ///< "attack", "parry", "dodge"
        gameplay::AttackKind kind = gameplay::AttackKind::Front;
    };
    std::optional<CombatRequest> m_combatRequest; // read per frame, used by the next fixed step
    std::optional<u32> m_combatTarget;            // K5: the locked enemy while the weapon is drawn
    std::optional<u32> m_lootTarget;              // K7: whose belongings the inventory window shows
    std::vector<Projectile> m_projectiles;        // arrows and bolts in flight (M11 part E)
    f32 m_rangedReload = 0.0f;                    // R2: seconds until the next shot
    bool m_drawRangedRequested = false;
    // Magic (M12 part C1).
    bool m_drawMagicRequested = false;
    std::optional<u32> m_runeRequested; // Z4: a rune key this frame
    u32 m_runeSlot = 0;                 // the last chosen rune place
    bool m_castHeld = false;            // Z5: the casting keys are held
    bool m_castScripted = false;        // ... held by a script (hero_cast)
    bool m_castWasHeld = false;         // in the step before
    struct HeroCast
    {
        std::string item; ///< the rune or scroll
        gameplay::SpellInfo spell;
        bool scroll = false;
        bool charging = false; ///< Z5: held, the stages grow
        u32 stages = 0;
        f32 seconds = 0.0f; ///< charging, or since the cast clip began
        bool cast = false;  ///< released: the clip plays, the spell acts at its "cast" event
        bool acted = false;
        std::string state; ///< the graph state played
        std::optional<u32> target;
        bool telekinesis = false; ///< M17 part T: held while the item floats
        std::optional<u32> swirl; ///< M17 V: the swirl round the hand from stage 2 of charging
    };
    std::optional<HeroCast> m_heroCast;
    struct TelekinesisRun
    {
        world::VobId vob;
        std::string item; ///< its Item instance
        gameplay::TelekinesisSettings settings;
        gameplay::TelekinesisFlight flight;
        Mat4 start{1.0f};      ///< the item's model matrix where it lay
        Vec3 centre{0.0f};     ///< the middle of its bounds there (the flight's point)
        f32 halfHeight = 0.0f; ///< from the middle down to its lowest point
        std::optional<u32> effect;
        f32 manaCarry = 0.0f;
        i32 hp = 0; ///< the hero's life when it began: a hit lets it fall
    };
    std::optional<TelekinesisRun> m_telekinesis; // M17 part T
    std::optional<u32> m_heroSummon;             // Z8: the hero's summoned creature (one at a time)
    struct Burning
    {
        f32 seconds = 0.0f; ///< left
        f32 tick = 0.0f;    ///< until the next damage
        std::optional<u32> effect;
        std::string caster;
    };
    std::map<u32, Burning> m_burning;              // decision B: who burns (creature id, ~0: the hero)
    render::SpellFxSettings m_spellFx;             // M17 part G: data/spell_fx.toml
    std::map<u32, render::FigureGlowState> m_glow; // flashes by creature id (~0: the hero)
    struct HeroTransform
    {
        std::string species;                         ///< "wolf"
        std::string npc;                             ///< the Npc instance with its values ("mon_wolf")
        std::unique_ptr<PlayerFigure> human;         ///< the hero's own figure, kept for the way back
        std::unique_ptr<gameplay::Character> animal; ///< the animal's values and life (Z7)
        gameplay::MovementSettings humanMovement;
        f32 cameraScale = 1.0f; ///< the camera's height (and distance) for the animal: its height / 1.8 m
    };
    std::optional<HeroTransform> m_transform; // Z7: the hero in an animal's shape
    std::string m_transformRequested;         // ... becomes this species at the next player step
    bool m_transformBackRequested = false;    // ... back at the next player step ("1", no life left, water)
    struct TransformOut
    {
        std::string species; ///< the shape to come; empty: human
        std::string state;   ///< the graph state of the transition clip
        f32 seconds = 0.0f;  ///< playing the transition clip (a swap event missing: at 2 s)
    };
    std::optional<TransformOut> m_transformOut; // the transition clip plays, the swap follows
    i32 m_heroAnimalAction = 0;                 // transformed: the animal graph's "action" for one step
    asset::VoiceLines m_voiceLines;
    u64 m_noticeCount = 0;            ///< notices so far (failureMessage)
    ui::Strings m_uiStrings;          ///< text/ui.<language>.toml (M14 part G; also headless)
    asset::ScriptTexts m_scriptTexts; ///< text/script.<language>.json (empty for German)
    mutable std::set<std::string, std::less<>> m_untranslated; ///< content texts reported once
    std::unordered_map<u64, MobRuntime> m_mobs;                // by vob id
    void lockpickNoticed(const MobRuntime& m);                 // witnesses of picking a lock (M9 part C)
    void storeDoors(world::WorldFile& file) const; // doors closed in the file, components.mob.open
    std::optional<MobUse> m_mobUse;
    std::vector<std::string> m_mobEvents;         // "open"/"close" of the hero's figure this step
    std::unordered_map<u64, MobBody> m_mobBodies; // collision of mob and mover vobs (doors turn theirs)
    std::map<u64, MoverRuntime> m_movers;         // dungeon D2, by vob id (in order: deterministic)
    std::map<u64, PlateRuntime> m_plates;         // dungeon D3, by trigger vob id
    bool m_platesPrimed = false;                  // false: the next plate step takes the weight quietly
    std::map<u64, TeleportRuntime> m_teleports;   // dungeon D4, by trigger vob id
    struct SpawnRuntime
    {
        bool spawned = false; ///< its NPCs were put in (at once, or an inactive one after on/trigger)
        bool fired = false;   ///< its targets were told that all are dead
    };
    std::map<u64, SpawnRuntime> m_spawnStates; // dungeon D6 / E8, by spawn vob id
    struct PendingTeleport
    {
        std::string source; ///< the teleporter's name
        Vec3 feet{0.0f};
        f32 yaw = 0.0f;
        bool silent = false;              ///< no effect, sound or flash
        std::optional<Vec3> keepVelocity; ///< the hero's velocity when he entered, kept at the target
    };
    std::optional<PendingTeleport> m_pendingTeleport;
    struct ScreenFade
    {
        Vec3 colour{1.0f};
        f32 seconds = 0.0f; ///< left
        f32 total = 0.0f;
    };
    ScreenFade m_screenFade;               // D4: white after a teleport, black after a fall or a level change
    std::optional<Vec3> m_arrivalVelocity; // D4: a fall through a trapdoor goes on in the world below
    bool m_fallUnhurt = false;             // D4: the next landing costs nothing (owner decision, question 6)
    std::optional<ItemUse> m_itemUse;
    std::optional<Document> m_document;
    std::optional<PendingPickpocket> m_pickpocket;
    std::mt19937 m_rng{std::random_device{}()};
    std::function<f32()> m_random;
    std::string m_scriptStamp; // newest script changes seen (hot reload)
    f64 m_scriptReloadTimer = 0.0;
    bool m_consoleOpen = false;
    bool m_consoleFocus = false; // give the input the keyboard on the next console frame
    std::vector<std::string> m_consoleLines;
    std::vector<std::string> m_consoleHistory;
    f32 m_figureExpressionWeight = 1.0f; // debug UI slider
    bool m_physicsDirty = true;          // set together with m_cullGridDirty and on terrain changes
    std::vector<u32> m_cullCandidates;   // per pass, reused
    bool m_multiDraw = true;             // [render] multi_draw: batches instead of one draw per mesh
    std::vector<render::MeshDrawItem> m_drawItems; // per pass, reused
    FrameTimes m_benchmarkTimes;
    std::vector<FrameTimeSummary> m_benchmarkResults;
    std::vector<render::FrameStats> m_benchmarkStats; // per viewpoint, of its last measured frame
    std::vector<render::BatchStats> m_benchmarkBatches;
    std::vector<u32> m_benchmarkTerrainChunks;
    std::vector<std::array<u32, 3>> m_benchmarkLods; // instances per level of detail, per viewpoint
    u64 m_benchmarkFrame = 0;
    render::MeshRenderer m_meshRenderer; // pipelines reference ShaderLibrary programs
    render::Environment m_environment;
    std::vector<render::PointLight> m_lights; // the world's (light vobs, the scene's torch)
    render::LightBudget m_lightBudget;        // [render] max_lights, light_distance, window_light_radius
    render::FigureCull m_figureCull;          // [render] figure_distance, figure_shadow_distance
    render::LightList
        m_frameLights; // this frame's: effects first, then the nearest visible (selectFrameLights)
    std::vector<render::PointLight>
        m_daylightLights; // window lights (components.light.daylight), as in the file
    mutable std::vector<render::IndoorVolume> m_indoorRooms; // indoorRooms(): boxes with their ambient factor
    mutable bool m_indoorRoomsDirty = true;
    mutable u64 m_indoorRoomsGeneration = 0; // counts the rebuilds of m_indoorRooms
    render::ParticleSystem m_particles;
    std::optional<audio::AudioSystem> m_audio; // M13: absent when switched off ([audio] enabled = false)
    audio::SoundDefs m_soundDefs;              // data/sounds.toml
    std::optional<render::ParticleRenderer> m_particleRenderer;
    std::unordered_map<std::string, std::shared_ptr<const render::EmitterDef>> m_effects; // nullptr: missing
    std::vector<render::ParticleInstance> m_particleAdditive;
    std::vector<render::ParticleInstance> m_particleAlpha;
    render::ShadowMap m_shadowMap;
    std::vector<render::Cascade> m_cascades;
    /// The cascades as last drawn into the shadow map: far ones are redrawn every 2nd/4th frame
    /// (shadowRedraw).
    std::vector<render::Cascade> m_cascadesDrawn;
    bool m_shadowCadence = true;         ///< [render] shadow_far_cadence
    std::array<u32, 4> m_cascadeDraws{}; ///< tiles drawn since start (debug UI, tests)
    bool m_shadowDebug = false;
    render::Camera m_camera;
    render::FreeFlyCamera m_flyCamera;
    bool m_mouseLook = false;
    std::string m_notice; // short message at the bottom of the screen (fly mode keys, "position copied")
    f64 m_noticeUntil = 0.0;
    f64 m_realTime = 0.0; // seconds of frames since start (notices)
    platform::Input m_input;
    platform::ActionMap m_actions;
    FixedStep m_fixedStep{1.0 / 60.0};
    FramePacer m_framePacer{0.0};
    Stopwatch m_frameTimer;
    f64 m_timeScale = 1.0;
    bool m_paused = false;
    bool m_initialized = false;
    bool m_quitRequested = false;
    u64 m_frameCount = 0;
    u64 m_simTicks = 0;
};
} // namespace g7
