#pragma once

// Animated figures (M6, internal to runtime): a skinned model played by the animation state machine of
// data/anim/<rig>.animgraph.toml - the hero (PlayerFigure: face, look-at, attachments, climbing) and the
// animals (Creature, part D3). They live behind a unique_ptr: the Animator points to the Skeleton, so neither
// may move.

#include <g7/ai/Waynet.hpp>
#include <g7/animation/Animator.hpp>
#include <g7/animation/Face.hpp>
#include <g7/animation/LookAt.hpp>
#include <g7/asset/AssetManager.hpp>
#include <g7/asset/FigureAssembly.hpp>
#include <g7/asset/SkinnedModel.hpp>
#include <g7/asset/TextureData.hpp>
#include <g7/gameplay/Character.hpp>
#include <g7/gameplay/Combat.hpp>
#include <g7/physics/Character.hpp>
#include <g7/render/Material.hpp>
#include <g7/render/SkinnedMesh.hpp>
#include <g7/runtime/Engine.hpp>

#include <array>
#include <deque>
#include <memory>
#include <optional>
#include <string>
#include <utility>
#include <vector>

namespace g7
{
/// What hero and animals share: model, animation, the poses drawn, the GPU side.
struct AnimatedFigure
{
    std::string path;      ///< VFS path of the figure (.glb or .figure.toml)
    std::string graphPath; ///< VFS path of the animation graph
    std::string variant;   ///< gait variant from the figure manifest ([anim] variant), empty: none
    std::string startState;
    /// Figures assembled at run time (*.figure.toml): the parts worn now (D2).
    std::optional<asset::FigureManifest> manifest;
    animation::Skeleton skeleton;
    animation::Animator animator;
    animation::FaceAnimator face;
    animation::LookAt lookAt; ///< invalid when the skeleton lacks its bones
    std::vector<Mat4> inverseBind;
    /// Poses of the last two fixed steps (after look-at); drawn interpolated between them.
    animation::Pose posePrevious;
    animation::Pose poseNow;
    animation::Pose poseDrawn;    ///< scratch
    std::vector<Mat4> modelSpace; ///< of the pose drawn this frame (sockets use it too)
    std::vector<Mat4> bones;      ///< skinning matrices of the pose drawn this frame
    u64 drawnFrame = ~u64(0);     ///< frame whose pose modelSpace/bones hold
    /// GPU side (absent without a device).
    render::SkinnedMesh mesh;
    render::MaterialSet materials;
    bool uploaded = false;
    std::vector<asset::Handle<asset::TextureData>> images; ///< parallel to SkinnedModelData::images
    /// The parts and clip sets stay loaded while the figure lives: the asset cache keeps an asset only while
    /// a handle holds it, and the next figure with the same body or the same sets finds them there.
    std::vector<asset::Handle<asset::SkinnedModelData>> partHandles;
    std::vector<asset::Handle<asset::AnimationSetData>> setHandles;
    std::vector<std::string> sockets; ///< bones named socket_*, for the debug UI
    std::deque<std::string> events;   ///< the last ones fired, newest first (debug UI)
    std::optional<std::array<std::array<u32, 4>, 2>> glowBones; ///< M17 part G: right, left forearm (lazily)

    virtual ~AnimatedFigure() = default;
};

/// The pose drawn in `frame`: between the last two steps at `alpha`, its model-space matrices and skinning
/// palette (CPU only, safe in a job: touches nothing but `f`). The morph weights go to the GPU separately.
void computeFigurePose(AnimatedFigure& f, f32 alpha, u64 frame);

/// A static model held by a socket bone (sword in the hand, torch, bow on the back).
struct FigureAttachment
{
    std::string socket;
    usize bone = 0;
    const LoadedModel* model = nullptr;
    std::unique_ptr<LoadedModel> owned; ///< procedural models (tests, debug UI)
    Mat4 offset{1.0f};                  ///< in the socket's space (a rune turned to show its sign)
};

struct PlayerFigure : AnimatedFigure
{
    /// Debug UI "Outfit": heads and kit pieces that fit the body `outfitFor` (paths relative to characters/).
    std::string outfitFor;
    std::vector<std::string> outfitHeads;
    std::vector<std::string> outfitGarments;
    std::string outfitError;
    std::vector<FigureAttachment> attachments;
    std::optional<Vec3> lookTarget; ///< world space
    /// Debug UI (F1, "Animation"): try things out.
    bool showSockets = false;
    bool lookAtCamera = false;
    std::string stickSocket; ///< socket holding the test stick, empty: none
    /// Per gameplay::LedgeClass: the climb clip's root movement from start to end (model space, +Z ahead)
    /// and its playing time; zero duration when the graph has no root-motion clip for it.
    std::array<Vec3, 3> climbRoot{};
    std::array<f32, 3> climbSeconds{};
    Vec3 climbMoved{0.0f}; ///< root motion summed up in the current climb
    f32 airSeconds = 0.0f;
    f32 fallSeconds = 0.0f;
    f32 moveWalk = 0.0f; ///< the graph's "move" state: its first forward blend point (m/s), 0: none
    f32 moveRun = 0.0f;  ///< ... and its last (a transformation takes the animal's gaits, M12)
    bool jumped = false; ///< a jump started in this fixed step
};

/// An animal for tests and the debug UI until M9 brings monsters with AI and collision (EngineCreatures.cpp).
struct Creature
{
    u32 id = 0;
    std::string species; ///< an animal, or the Npc instance of an inserted NPC
    /// NPCs (M8 part D): values and inventory from their Npc instance (pickpocketing).
    std::unique_ptr<gameplay::Character> character;
    bool pickpocketed = false; ///< tried once (Gothic: one try per NPC)
    /// Human NPCs (M9): a capsule like the hero's, walking along a route over the waynet.
    std::optional<physics::CharacterController> body;
    std::optional<ai::Route> route;
    usize routeIndex = 0;
    std::string routeGoal; ///< the way point or freepoint walked to
    bool running = false;
    bool trotting = false; ///< the route at the trot speed (running wins)
    f32 stuckSeconds = 0.0f;
    u32 replans = 0;
    usize progressIndex = ~usize(0); ///< route point the progress is measured to
    f32 progressDistance = 0.0f;     ///< the shortest way to it so far
    // Behaviour (M9 part B, EngineAi.cpp): command queue, script state, routine, ambient animation,
    // freepoint.
    struct Command
    {
        enum class Kind : u8
        {
            GoTo,
            GoToFreepoint,
            Turn,
            Play,
            Stop,
            Wait,
            Say,
            Follow,    ///< the player, for `value` seconds, at about `distance`
            Flee,      ///< away from `text` (the player or an NPC), running, for `value` seconds
            GoToPoint, ///< to `point`
            Roam,      ///< to a random point within `value` metres of the way point `text`
            UseMob,    ///< a mob of type `text` within `value` m: to its slot, sit/lie/work; `item`: loop
                       ///< variant
            LeaveMob,  ///< stand up from the mob in use (its leave clip)
        };
        Kind kind = Kind::Wait;
        std::string text;    ///< target, ambient, freepoint type, words
        std::string item;    ///< Play: the item taken into the hand (broom, mug)
        f32 value = 0.0f;    ///< seconds, radius
        f32 distance = 1.5f; ///< GoTo/Follow the player: how near
        Vec3 point{0.0f};    ///< GoToPoint
        bool run = false;
        bool trot = false; ///< animals with a trot (wolf): between walking and running
    };
    std::deque<Command> commands;
    bool commandRunning = false;
    f32 commandTime = 0.0f;
    std::string state;       ///< zs_... running, empty: none
    std::string stateAt;     ///< the way point it was started for
    bool stateBegun = false; ///< begin() ran (not while far away)
    f32 stateLoopTime = 0.0f;
    f32 loopTimer = 0.0f;
    std::string routine;   ///< rtn_...
    i32 routineEntry = -1; ///< entry whose state runs, -1: none (or interrupted)
    std::string ambient;   ///< "sit_ground" while playing amb_sit_ground
    enum class AmbientPhase : u8
    {
        None,
        In,
        Loop,
        Out,
    } ambientPhase = AmbientPhase::None;
    i32 freepoint = -1; ///< reserved freepoint index
    /// A mob in use (M13+: NPCs at tables, benches, anvils, beds; like Gothic's AI_UseMob).
    struct MobUse
    {
        enum class Phase : u8
        {
            Approach,
            Turn,
            Enter,
            Loop,
            Leave,
        };
        u64 vob = 0;
        u32 slot = 0;
        Vec3 feet{0.0f};
        f32 yaw = 0.0f;
        std::string type;
        std::string variant; ///< loop variant ("drink", "talk"), empty: the plain loop
        Phase phase = Phase::Approach;
        std::string state; ///< the graph state played, empty: timed
        f32 time = 0.0f;
        std::optional<Vec3> cameFrom; ///< where it stood when it set off to the mob (the way back out)
    };
    std::optional<MobUse> mob;
    /// The way out after standing up from a mob: the point a little outside the slot, then where it set off
    /// to the mob. Standing on the slot it may touch the bed or bench, and the room's way points may lie
    /// behind the furniture; the next way starts with these steps back if none starts where it stands.
    std::vector<Vec3> mobExit;
    /// The route point it was walking to when its walk was cut off (a new state, npc_clear): a new way that
    /// cannot start where it stands (on a steep stair) goes on to it first.
    std::optional<Vec3> walkOn;
    std::optional<f32> turnTo; ///< yaw to turn to
    bool simulated = true;     ///< near enough to the player (AI LOD)
    bool lodAllowed = true; ///< among the [ai] max_simulated nearest (or fighting, talking): may be simulated
    bool animationOnly = false; ///< out by the count, but visible and near: animated, no AI (M17 perf part D)
    /// Clip events of this step, collected while the figures animate in parallel and fired afterwards in
    /// creature order (M17 perf part C2).
    std::vector<std::pair<std::string, std::string>> pendingEvents;
    /// The item of the ambient animation: taken at its event item_to_hand, put away at item_from_hand.
    std::string handItemWanted;
    // Perception (M9 part C, EnginePerception.cpp).
    f32 sight = 25.0f;     ///< metres (Perception.sight, Npc senses.sight)
    f32 sightCos = 0.643f; ///< cos of half the cone (100 degrees)
    f32 hearing = 1.0f;    ///< factor on noise radii
    f32 perceptionTimer = 0.0f;
    bool seesPlayer = false;
    f64 lastSawPlayer = -1e9;     ///< sim seconds
    bool reportedFighter = false; ///< assess_fighter sent for the drawn weapon
    f64 heardUntil = 0.0;         ///< noises up to this time are heard already
    bool followPlayer = false;    ///< Follow command running
    bool talking = false;         ///< in a dialogue with the player (M10): stands, faces him
    bool approaching = false;
    u64 openedDoor = 0;               ///< vob of the door it opened on its way (closes it behind itself)
    bool openedFromSwingSide = false; ///< ... from the side its leaf swings to (behind it: the other side)
    // Combat (M11, EngineCombat.cpp).
    gameplay::Fighter fighter;
    gameplay::Swing swing;         ///< the current swing: targets hit, the blade, blocked
    gameplay::Knockback knockback; ///< pushed back by a hit
    std::string fightState;        ///< the graph state of its move (clip-timed), empty: timeline
    f32 combatStance = 0.0f;       ///< seconds it keeps its weapon raised after fighting              ///<
                                   ///< walks up to the player for an important Info (approach = true)
    const LoadedModel* handItem = nullptr; ///< drawn at socket_hand_r
    usize handBone = 0;
    std::unique_ptr<AnimatedFigure> figure;
    Vec3 position{0.0f}; ///< feet, after the last fixed step
    Vec3 positionBefore{0.0f};
    f32 yaw = 0.0f; ///< radians, 0 = facing -Z, positive left (as the player)
    f32 yawBefore = 0.0f;
    // Parameters of the graph, set by the caller (AI with M9) or the showcase.
    f32 speed = 0.0f;
    f32 turn = 0.0f;
    i32 action = 0; ///< one step: 1 attack_1, 2 attack_2, 3 hit, 4 threaten
    bool eat = false;
    bool sleep = false;
    bool dead = false;
    bool rest = false;       ///< graph "dormant": its resting loop (statue, rolled up), dungeon D6
    bool guard = false;      ///< graph "guard": over its treasure (Kellermutter, phase 3)
    bool weakOpen = false;   ///< Creatures.<species>.weak counts (npc_set_weak; Kellermutter phase 3)
    bool sideSwing = false;  ///< its blow now sweeps in from the side (t_scythe_l/r): a wider hit angle
    std::string spawn;       ///< dungeon D6: the spawn marker that put it in, empty: none
    bool dormant = false;    ///< dungeon D6: resting until it wakes (saved; the behaviour is Lua's)
    bool moveAcross = false; ///< Creatures.<species>.move_axis = "x": walks sideways (a crab)
    std::string heldItem;    ///< npc_hold (dungeon D6): the item shown at handBone, empty: none
    std::string glow;        ///< Creatures.<species>.glow: its species (a light at a socket), empty: none
    gameplay::DamageByType
        reflectPending;       ///< Creatures.<species>.reflect: thrown back at the event "reflect"
    i32 splinters = 0;        ///< Creatures.<species>.splinter: crystals knocked off so far
    f32 acrossYaw = 0.0f;     ///< the turn of its figure against its course while walking sideways
    f32 curledSeconds = 0.0f; ///< > 0: rolled up after a heavy hit (Creatures.<species>.curl), graph "curled"
    bool asleep = false;      ///< M12 (Z6): put to sleep by a spell, until hurt or the time is over
    std::optional<u32> sleepEffect; ///< its effect over the head
    bool summoned = false;          ///< M12 (Z8): called by a spell; vanishes when its time is over
    f32 summonSeconds = 0.0f;       ///< ... in this many seconds (2 s after its death)
    bool vanished = false;          ///< gone: not drawn, not updated, no body (scripts still find it dead)
    /// M12 part D: a spell it casts - acts at the cast clip's "cast" event (or after a moment without one).
    struct Cast
    {
        gameplay::SpellInfo spell;
        std::optional<u32> target; ///< creature id, kHeroId (~0) for the hero; nullopt: itself
        std::string state;         ///< the graph state played, empty: none
        f32 seconds = 0.0f;
        bool acted = false;
    };
    std::optional<Cast> cast;
    f32 debugHold = 0.0f;   ///< debug (npc_debug_hold): seconds it stays put although it walks, as if wedged
    f32 magicStance = 0.0f; ///< seconds it keeps the magic stance after casting
    f32 walkSpeed = 0.0f;   ///< blend points of the graph's "move" state: the first moving one, the last one,
    f32 runSpeed = 0.0f;    ///< and one in between (animals with a trot, figuren #200); 0: none
    f32 trotSpeed = 0.0f;
    bool showcase = false; ///< goes through all its actions in turn
    u32 showcaseStep = 0;
    f32 showcaseTime = 0.0f;
};

/// The editor's routine ghost (M16 part E, decision 8): an NPC's figure at rest, outside the game.
struct Engine::GhostFigureState
{
    std::string npc; ///< whose figure is loaded
    std::unique_ptr<AnimatedFigure> figure;
    Vec3 feet{0.0f};
    f32 yaw = 0.0f;
    bool shown = false;
};
} // namespace g7
