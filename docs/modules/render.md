# render

**Zweck:** Darstellung. OpenGL 4.5+ Core (ADR 0003; 4.6 bevorzugt) hinter einer dünnen RHI-Schicht, damit
später ein Vulkan-Backend möglich bleibt.

## Bestand (M2)

### `Device.hpp` – Wurzel der RHI
```cpp
namespace g7::render {
using GlProc = void (*)(); using GlLoader = GlProc (*)(const char*);   // = platform::GlContext::procAddress
struct DeviceInfo { std::string vendor, renderer, version; i32 major, minor; };
class Device {
public:
    static Result<std::unique_ptr<Device>> create(GlLoader, bool debugOutput);  // glad laden, >= 4.5 prüfen
    const DeviceInfo& info() const;
    std::optional<GpuMemory> memory() const;  // {totalKb, availableKb} der ganzen GPU, nur mit GL_NVX_gpu_memory_info (MD0)
    void beginFrame(u32 width, u32 height, const Vec4& clearColor);  // Default-FB, Viewport, Clear
    std::vector<u8> readPixels(i32 x, i32 y, i32 w, i32 h) const;   // RGBA8, untere Zeile zuerst
    u32 debugMessageCount(DebugSeverity) const; u32 debugErrorCount() const;
};
}
```
- Setzt einen aktuellen GL-Kontext voraus (`platform::GlContext`), der das Device überlebt.
- **Debug-Output** (Debug-Build, synchron): Fehler und hoher Schweregrad → `ERROR`, sonstige mittlere/niedrige
  Meldungen → `WARN`, Performance-Hinweise und Notifications → `DEBUG`. Dieselbe Meldungs-ID wird höchstens
  5-mal geloggt (`DebugOutput.hpp`: `logLevelFor`, `DebugMessageFilter`, ohne GPU testbar).
- Ohne glad (Preset `nodeps`) baut das Modul ohne GL-Backend; `Device::create` meldet dann einen Fehler.

### RHI – `rhi/Types.hpp`, `rhi/Resources.hpp`, Erweiterungen von `Device`
Keine GL-Typen in öffentlichen Headern; die Abbildung auf GL liegt in `src/rhi/GlMapping.hpp`.
```cpp
namespace g7::render::rhi {
enum class Format { R8, RG8, RGBA8, RGBA8_SRGB, RGBA16F, R32F, Depth24Stencil8, Depth32F,
                    BC7, BC7_SRGB, BC5 };   // Blockformate: 4x4 Pixel je 16 Byte, BC5 = RG (Normal-Maps)
enum class VertexFormat { Float1..Float4, UNorm8x4 };  enum class IndexType { U16, U32 };
enum class Topology { Triangles, Lines };  enum class CullMode { None, Back, Front };
enum class CompareOp { Never, Less, LessEqual, Equal, Greater, GreaterEqual, Always };
enum class BlendMode { Opaque, Alpha, Additive };  enum class Filter { Nearest, Linear };  enum class Wrap { Repeat, Clamp, Mirror };
u32 bytesPerPixel(Format); bool isDepthFormat(Format); bool hasStencil(Format); u32 vertexFormatSize(VertexFormat);
bool isCompressed(Format); usize imageSize(Format, w, h);   // Bytes einer Ebene (bei Blockformaten ganze Blöcke)
u32 indexSize(IndexType); u32 mipLevelCount(w, h); u32 mipSize(size, level);

class Buffer        { Result<void> update(offset, span); usize size(); BufferUsage usage(); };      // BufferDesc{size, Static|Dynamic, initialData}
class Texture       { Result<void> upload(level, span); Result<void> generateMipmaps(); const TextureDesc& desc(); };  // TextureDesc{w, h, format, mipLevels (0 = Kette)}
class Sampler       {};   // SamplerDesc{min/mag/mip-Filter, wrapU/V, maxAnisotropy, optional compare (Schatten)}
class ShaderProgram { void setUniform(name, i32|f32|Vec2|Vec3|Vec4|Mat4); };                      // ShaderDesc{vertex-, fragmentSource, debugName}
class Pipeline      {};   // PipelineDesc{program, attributes{location, format, offset}, vertexStride, topology, cull, depthTest/Write/Compare, blend}
class Framebuffer   { u32 width(), height(); };  // FramebufferDesc{colors, depth}; auch nur Tiefe (Schatten)
}
// Device:
Result<Buffer|Texture|Sampler|ShaderProgram|Pipeline|Framebuffer> create…(desc);
void bindFramebuffer(const Framebuffer*);  /* nullptr = Fenster */  void setViewport(x, y, w, h);
void setScissor(optional<PixelRect>);       // Pixel, Ursprung unten links; gilt auch für clear; beginFrame schaltet ab
void clear(optional<Vec4> color, optional<f32> depth);
void bindPipeline(const Pipeline&);  void bindVertexBuffer(const Buffer&, offset);  void bindIndexBuffer(const Buffer&, IndexType);
void bindTexture(unit, const Texture&, const Sampler&);  void bindUniformBuffer(slot, const Buffer&);
void draw(count, first);  void drawIndexed(count, first, baseVertex = 0);   // baseVertex: mehrere Meshes, 16-Bit-Indizes
std::vector<u8> readPixels(x, y, w, h, const Framebuffer* = nullptr);  std::vector<u8> readBuffer(const Buffer&, offset, size);
const FrameStats& stats();   // drawCalls, triangles, pipelineChanges, textureBinds – Reset in beginFrame
```
- **Komprimierte Texturen (M3):** BC7 (Farbe, linear oder sRGB) und BC5 (zweikanalige Normal-Maps) werden je
  Mip-Ebene fertig hochgeladen (`glCompressedTextureSubImage2D`); `generateMipmaps()` lehnt sie ab, als Render-Ziel
  sind sie nicht erlaubt. Ist die Normal-Textur eines Materials BC5, setzt `MaterialSet` `Material::normalTwoChannel`
  und `mesh.frag` rekonstruiert `z = sqrt(max(0, 1 − x² − y²))`.
- **`createTexture(Device&, const asset::TextureData&, bool colour)`** (`TextureUpload.hpp`): RGBA8 (ungekochte
  PNG/JPEG) sRGB nach Verwendung (Farbe ja, Normalen/Daten nein) mit Mip-Kette von der GPU; BC7 sRGB laut Daten (aus
  KTX2); BC5 linear; gekochte Formate mit allen mitgelieferten Ebenen. `MaterialSet::ImageLookup` liefert
  `const asset::TextureData*`; die Pfad-Variante lädt `.ktx2` über `decodeKtx2`, sonst PNG/JPEG.
- **RAII, nur verschiebbar**, erzeugt über das `Device` (wie in Vulkan). Jedes GL-Objekt steckt in einem
  `rhi::Handle` mit prozessweit eindeutiger `uid`; der Zustands-Cache vergleicht uids, nie GL-Namen
  (gelöschte Namen werden vom Treiber wiederverwendet).
- **Unmittelbarer Kontext statt CommandList:** `Device` führt Binds/Draws direkt aus und überspringt
  redundante Zustandswechsel (Pipeline, Programm, Cull/Depth/Blend, Textur/Sampler pro Einheit).
  Eine aufzeichnende `CommandList` erst mit Multithreading (M17).
- **Fehler:** erwartbare Fehler als `Result` (Shader-Compiler-/Linker-Log mit Zeilen, unvollständiger
  Framebuffer, Größe 0, Update auf statischen Buffer, falsche Upload-Größe); Programmierfehler `G7_ASSERT`.
- **Konventionen:** Vorderseiten gegen den Uhrzeigersinn; ein Vertex-Buffer pro Pipeline (interleaved,
  Bindung 0); Uniform-Blöcke/Sampler über GLSL `layout(binding = N)`; anisotrope Filterung wird auf den
  Treiberwert begrenzt (`DeviceInfo::maxAnisotropy`, 1 = nicht verfügbar) und nur bei linearem Min-Filter
  gesetzt (bei Nearest wäre das Ergebnis treiberabhängig – Mesa filtert dann trotzdem).
- Shader-Compilerausgaben aus dem Debug-Callback laufen nur auf Debug-Level, weil
  `createShaderProgram` das vollständige Log als Fehler zurückgibt.

### Shader-System – `ShaderPreprocessor.hpp`, `ShaderLibrary.hpp`
```cpp
namespace g7::render {
using ShaderFileReader = std::function<Result<std::string>(std::string_view path)>;
struct PreprocessedShader { std::string source; std::vector<std::string> files; };   // files[i] = #line-Quelle i
Result<PreprocessedShader> preprocessShader(path, const ShaderFileReader&, std::span<const std::string> defines = {});
std::string mapShaderLog(std::string_view log, std::span<const std::string> files);   // "0:12(5)" -> "datei:12(5)"

struct ShaderKey { std::string vertexPath, fragmentPath; std::vector<std::string> defines; };
class ShaderLibrary {
public:
    ShaderLibrary(Device&, fs::Path shaderRoot);
    Result<rhi::ShaderProgram*> load(std::string_view name, const ShaderKey&);   // stabiler Zeiger
    rhi::ShaderProgram* find(std::string_view name);
    u32 reloadChanged();                                  // Zeitstempel prüfen, geänderte neu kompilieren
    void setHotReload(bool enabled, f64 pollIntervalSeconds = 0.5);  void update(f64 now);
};
}
```
- **Präprozessor** (ohne GL, mit In-Memory-Dateien testbar): `#include "pfad"` relativ zum Shader-Verzeichnis,
  jede Datei höchstens einmal, Zyklen sind Fehler; `#version` muss in Zeile 1 der Hauptdatei stehen,
  Defines (`"NAME"` / `"NAME WERT"`) werden direkt dahinter eingefügt. `#line Zeile Quelle` vor und nach jedem
  Include; `mapShaderLog` übersetzt Treiber-Logs (Mesa `0:12(5)`, Intel/AMD `0:12:`, NVIDIA `0(12)`) zurück auf
  `datei:zeile`.
- **Hot-Reload:** `ShaderLibrary` merkt sich alle beteiligten Dateien (inkl. Includes) mit Änderungszeit und
  prüft sie höchstens alle 0,5 s. Ein Programm behält über Reloads hinweg seine Adresse; **Pipelines verweisen
  auf ihr `ShaderProgram`** (statt dessen GL-Namen zu kopieren) und nutzen beim nächsten Bind die neue Version.
  Ein fehlerhafter Reload behält die alte Version und loggt den Fehler mit Datei und Zeile.
  Dateiüberwachung durch das Betriebssystem folgt mit dem Asset-System (M3).
- **Engine-Shader** liegen in `engine/render/shaders/` (`background.vert/.frag`, `common/color.glsl`) und werden
  beim Bauen nach `<exe>/shaders/` kopiert. `[render] shader_hot_reload` (Standard: an im Debug-Build) und
  `[render] shader_dir` (z. B. auf das Quellverzeichnis zeigen, damit Änderungen nicht beim nächsten Build
  überschrieben werden).

### Kamera – `Camera.hpp`
```cpp
struct Camera { Transform transform; f32 fovY = 70°, nearPlane = 0.1f, farPlane = 1500.0f, aspect;
                Mat4 view() const; Mat4 projection() const; Mat4 viewProjection() const; Frustum frustum() const; };
struct FreeFlyInput { Vec3 move; /* x rechts, y Welt-oben, z vorwärts */ f32 turn; Vec2 lookDelta; bool fast; };
class FreeFlyCamera { f32 speed, fastFactor, sensitivity, turnRate;
                      void attach(const Camera&); void update(Camera&, const FreeFlyInput&, f64 dt); };
```
- `windowCenter`, `windowHalfSize` (M14 Teil D): Bildfenster der Projektion (Off-Axis) für die Inventar-Zellen; die
  Vorgaben (0, 1) zeigen alles.
- Blickrichtung −Z der Transform, +Y oben; Projektion **Reverse-Z** (ADR 0002): `Device` stellt
  `glClipControl(…, ZERO_TO_ONE)` ein, `beginFrame` löscht Tiefe mit 0, `PipelineDesc::depthCompare` ist
  standardmäßig `GreaterEqual`. Skalierung der Kamera-Transform wird ignoriert.
- `FreeFlyCamera` (Debug, bis zur Spielfigur in M5): fliegt in Blickrichtung, hoch/runter entlang Welt-Y,
  Diagonalen normiert, Pitch auf ±89° begrenzt, `attach` übernimmt die aktuelle Ausrichtung ohne Sprung.

### Statische Meshes – `Mesh.hpp`
```cpp
class Mesh { static Result<Mesh> create(Device&, const asset::MeshData&);
             static std::vector<rhi::VertexAttribute> vertexLayout();  static constexpr u32 kVertexStride = 48;
             void bind(Device&) const; void draw(Device&, usize submesh) const;
             std::span<const asset::Submesh> submeshes() const; const AABB& bounds() const; };
```
- Ein Vertex-Buffer (`asset::Vertex`, Attribute 0–3: Position, Normale, UV, Tangente), ein u32-Index-Buffer.
- Shader `mesh.vert/.frag` (siehe Materialien und Licht).

### Skinned Meshes – `SkinnedMesh.hpp`, `common/skinning.glsl` (M6 Teil C)
```cpp
class SkinnedMesh { static Result<SkinnedMesh> create(Device&, const asset::SkinnedModelData&, u32 lod);
                    void bind(Device&) const; void draw(Device&, usize submesh) const;
                    usize morphCount() const; void setMorphWeights(std::span<const f32>); };
void MeshRenderer::drawSkinned(Device&, const SkinnedMesh&, const MaterialSet&, const Mat4& model,
                               std::span<const Mat4> bones, const Camera&);
void MeshRenderer::drawShadowSkinned(..., std::span<const Mat4> bones, const Cascade&);
```
- Alle Teile einer LOD-Stufe in einem Vertex-/Index-Buffer; Vertex = `asset::Vertex` + 4 Knochenindizes (u16,
  Attribut 5, `VertexFormat::UInt16x4` → `uvec4`) + 4 Gewichte (Attribut 6), 72 Byte.
- Knochen: Uniform-Block 2 (`uBones[128]`, `asset::kMaxBones`), Skinning-Matrix = Modellraum-Knochen ·
  Inverse-Bind. Shader-Varianten mit `SKINNED` (`mesh_skinned`, `mesh_alpha_test_skinned`, `shadow_skinned`, …).
- Morph-Targets auf der CPU: geänderte Gewichte → nur der betroffene Vertex-Bereich wird hochgeladen
  (Puffer `Dynamic`); LOD-Stufen ohne Targets ignorieren Gewichte.
- Nicht im Multi-Draw (einzelne Draws; für viele NPCs später Instancing/Knochen-Puffer, M9).

### Texturen – `TextureUpload.hpp`
```cpp
struct TextureUpload { bool srgb = true; bool mipmaps = true; std::optional<f32> alphaCutoff; };
Result<rhi::Texture> createTexture(Device&, const asset::ImageData&, TextureUpload = {});   // RGBA8(_SRGB), volle Mip-Kette
Result<rhi::Texture> createSolidTexture(Device&, u8 r, u8 g, u8 b, u8 a, bool srgb = true);  // 1x1, Ersatz
std::vector<u8> Device::readTexture(const rhi::Texture&, u32 level) const;                 // RGBA8, Tests/Debug
```
- Zeilen in Dateireihenfolge hochgeladen: UV (0,0) liest das Texel oben links – wie glTF, ohne Spiegeln.
- Farbtexturen sind sRGB (Hardware dekodiert beim Sampeln), Datentexturen (Normalen, Masken) linear.
- Mipmaps auf der GPU erzeugt; Materialsampler mit anisotroper Filterung aus `[render] anisotropy` (Standard 8).
- **Alpha-Test mit erhaltener Bedeckung** (Hinweis figuren zu Stoppel-Bärten, 2026-10-08): Die Farbtextur eines
  Materials mit `alphaMode` MASK bekommt ihre Mip-Kette auf der CPU (`asset::buildMipChain`). Jede Stufe skaliert ihr
  Alpha so, dass der Anteil der Texel über `alphaCutoff` dem der Stufe 0 gleicht (`asset::preserveAlphaCoverage`,
  nach Castaño). So dünnen Bärte, Haare und Blätter in der Ferne nicht aus; feine Punkte verschmelzen dabei zu einer
  gleich dichten Fläche.
  - Gilt für ungekochte Texturen (`MaterialSet` → `TextureUpload::alphaCutoff`, Cache-Schlüssel mit Cutoff) und für
    gekochte (`g7-cook` Version 4 schreibt die Kette so ins KTX2).
  - Ohne MSAA gibt es kein alpha-to-coverage.
- **Farbraum:** Alle Szenen-Shader rechnen und schreiben **linear** (HDR, Werte über 1 erlaubt) in das
  `SceneTarget`; erst der Post-Pass tonemappt und kodiert nach sRGB (siehe „Nebel, HDR und Tonemapping“).

### Materialien – `Material.hpp`
```cpp
struct Material { const rhi::Texture *baseColor, *normal, *emissive; Vec4 baseColorFactor; Vec3 emissiveFactor;
                  f32 normalScale, alphaCutoff; asset::AlphaMode alphaMode; bool doubleSided; };
struct ExternalImage { const asset::TextureData* data; std::string cacheKey; u64 version; }; // aus Zeiger implizit
class MaterialSet  { using ImageLookup = std::function<ExternalImage(const asset::ImageSource&)>;
                     static Result<MaterialSet> create(Device&, const asset::MeshData&, const ImageLookup&,
                                                       std::shared_ptr<const MaterialDefaults> = {},
                                                       TextureCache* = nullptr);                   // Engine: über das VFS
                     static Result<MaterialSet> create(Device&, const asset::MeshData&, const fs::Path& modelDir); // Werkzeuge/Tests
                     const Material& operator[](usize) const; usize size() const; };
class MeshRenderer { static Result<MeshRenderer> create(Device&, ShaderLibrary&, f32 anisotropy);
                     void draw(Device&, const Mesh&, const MaterialSet&, const Mat4& model, const Camera&); };
```
- **Bewusst schlicht/stilisiert** (kein PBR): Basisfarbe × Textur, Tangentenraum-Normal-Map mit `normalScale`,
  Emissive (nach dem Licht addiert), Alpha-Modi wie glTF.
- `MaterialSet` lädt jedes Bild einmal je Verwendung (Farbe sRGB, Normalen linear); fehlende/kaputte Bilder →
  neutrale 1×1-Ersatztexturen (weiß bzw. flache Normale) mit Warnung. Texturen bleiben beim Verschieben gültig.
- **Textur-Cache** (`TextureCache`, `MeshRenderer::textureCache()`): Bilder mit Cache-Schlüssel (VFS-Pfad + Version
  aus dem `AssetManager`) lädt die Engine **einmal für alle Modelle** hoch – je Pfad, sRGB/linear und Version eine
  Textur. Die `MaterialSet`s halten sie per `shared_ptr` (Referenzzählung), der Cache nur schwach: Sobald das letzte
  Modell sie freigibt (Weltwechsel), ist sie aus dem VRAM. Hot-Reload: Die neue Version ist eine neue Textur, Modelle
  wechseln beim Neu-Hochladen; die alte geht mit dem letzten. Viele Häuser auf wenigen Trim-Sheets kosten so die
  Sheets einmal. Ohne Schlüssel (Werkzeuge, Tests mit Zeiger-Lookup) lädt jedes Set eigene Texturen. Das Log nennt
  nach dem Laden die Zahl der Bild-Texturen auf der GPU.
- `MeshRenderer`: Pipelines für Opak / Alpha-Test / Blend × einseitig / beidseitig. **Alpha-Test** ist eine
  Shader-Variante (`#define ALPHA_TEST` über die ShaderLibrary – `discard` schaltet Early-Z ab, also nur wo nötig);
  **Blend** ohne Tiefenschreiben, nach allen opaken Submeshes (Sortierung nach Distanz mit der Render-Szene);
  **doubleSided** schaltet Culling ab und dreht die Normale der Rückseite. Texturen: Einheit 0 Basisfarbe, 1 Normale,
  2 Emissive.

### Licht – `Lighting.hpp`, `common/lighting.glsl`
```cpp
struct Environment { Vec3 sunDirection; /* zur Sonne */ Vec3 sunColor; f32 sunIntensity; Vec3 ambientSky, ambientGround; };
struct PointLight { Vec3 position; f32 radius; Vec3 color; f32 intensity; };
class LightList { static constexpr u32 kMaxPerFrame = 256, kMaxPerObject = 8;
                  void clear(); void add(const PointLight&); void selectFor(const AABB&, std::vector<u32>&) const; };
f32 pointLightAttenuation(f32 distance, f32 radius);   // = Shader-Formel
struct GpuLighting; GpuLighting packLighting(const Environment&, const LightList&);   // std140, UBO-Bindung 0
// MeshRenderer::setLighting(Device&, const Environment&, const LightList&) einmal pro Frame, dann draw(...)
```
- **Verfahren (entschieden, ehemals offene Frage):** einfaches Forward mit Licht-Limit pro Objekt. Die CPU wählt
  für jedes Objekt (Welt-Bounds) bis zu 8 Punktlichter, deren Reichweite es erreicht – nächste zuerst, bei
  Gleichstand Einfügereihenfolge. Alle Lichter des Frames (≤ 256, darüber Warnung) liegen in einem UBO, pro Draw
  gehen nur die Indizes mit. Clustered Forward erst, wenn > 32 Lichter gleichzeitig sichtbar sind oder große
  Gelände-Meshes (M4) es verlangen.
- **Lichter je Bild** (`selectFrameLights`, `LightBudget`; engine.toml `[render] max_lights` 128, `light_distance`
  120 m, `window_light_radius` 25 m): Effektlichter (Feuer, Magie, die Fackel) kommen immer zuerst; dann von den
  Lichtern der Welt und den Fensterlichtern die, deren Kugel im Sichtkegel liegt, die nächsten (Abstand zur
  Reichweite) zuerst, bis `max_lights`. Weltlichter nur, wenn ihre Reichweite näher als `light_distance` kommt,
  Fensterlichter nur bis `window_light_radius`. Leonberg (220 Weltlichter, 151 Fensterlichter) blieb vorher jedes
  Bild über 256 (Warnung, Fensterlichter und Fackel fielen weg); jetzt ≤ 128, die Fackel immer dabei.
  `Engine::frameLights()`.
  - **Gepinnte Lichter** (`LightList::addPinned`, `selectFrameLights(pinned, …)`): vor allen anderen, auch über
    `max_lights` hinaus, und für jedes Objekt, das sie erreichen, als erste seiner 8 gewählt. Genutzt vom Lichtzauber
    (`spl_light`), damit seine Kugel nie für ein anderes Licht wegfällt.
  - **Offen:** Schatten von Punktlichtern gibt es nicht (nur die Sonne hat Schattenkarten); auch der Lichtzauber
    wirft keine. Dafür bräuchte es Würfel-Schattenkarten und einen eigenen Durchgang (Projektinhaber 2026-11-26: vorerst
    ohne).
- **Lichtmodell (stilisiert):** Hemisphären-Ambient (Himmel/Boden nach Normalen-Y gemischt) + Lambert-Sonne +
  Punktlichter mit Abfall `saturate(1 − (d/r)⁴)² / (d² + 1)` (Meter; genau 0 am Radius). Keine Glanzlichter.
- **Räume** (Zonen `indoor`, world.md „Zonen“): Das Ambient wird je Fläche mit dem Faktor ihres Raums multipliziert
  (`IndoorVolume::ambient`: `daylight` der Zone, sonst `[indoor] ambient` bzw. `ambient_windowless`); jeder Raum
  blendet über `indoorAmount` von 1 zu seinem Faktor, ineinanderliegende Räume: der kleinste
  (`indoorAmbientFactor` in `common/lighting.glsl`, gleiche Formel `render::indoorAmbientFactor`); bis zu 32 gedrehte
  Boxen im Lighting-UBO (`GpuLighting::indoorBoxes`, Faktoren in `indoorAmbient`, vier je vec4).
- Flackern von Fackeln ist Welt-/Spiellogik (ändert Lichtwerte pro Frame), kommt mit den Vobs (M4).
- Ohne `setLighting` gilt neutrales Licht (weißes Ambient, keine Sonne).

### Schatten – `Shadows.hpp`, `shadow.vert/.frag`
```cpp
struct ShadowSettings { u32 cascades = 4, resolution = 2048; f32 distance = 150, splitLambda = 0.75f,
                        casterExtension = 200, depthBias = 1, slopeBias = 2, normalOffset = 1.5f; };
struct Cascade { Mat4 viewProjection; f32 splitNear, splitFar, texelWorldSize; Vec4 atlasRect; };
std::vector<f32> cascadeSplits(near, distance, cascades, lambda);
std::vector<Cascade> computeCascades(const Camera&, const Vec3& sunDirection, const ShadowSettings&);
class ShadowMap { static Result<ShadowMap> create(Device&, const ShadowSettings&);
                  void begin(Device&); void beginCascade(Device&, u32 index) const; };
// MeshRenderer: drawShadow(Device&, mesh, materials, model, cascade); setLighting(..., const ShadowFrame*)
```
- **Cascaded Shadow Maps für die Sonne**, alle Kaskaden in **einem Tiefen-Atlas** (2×2 Kacheln, `Depth32F`,
  Standard 4 × 2048² = 64 MB), Schattentiefe nicht umgekehrt (0 = zur Sonne hin).
- **Aufteilung** praktisches Schema (λ = 0,75 zwischen logarithmisch und gleichmäßig) bis `distance`
  (Standard 150 m), Ausblenden über die letzten 10 %.
- **Kein Flimmern:** jede Kaskade umschließt ihren Frustum-Abschnitt mit einer Kugel (Größe unabhängig von der
  Kameradrehung), die Lichtmatrix ist auf ganze Texel ausgerichtet; die Lichtbox reicht `casterExtension` Meter
  zur Sonne, damit auch Werfer hinter der Kamera Schatten ins Bild werfen.
- **Gegen Akne:** Polygon-Offset im Schattenpass (`rhi::PipelineDesc::depthBias`, konstant + neigungsabhängig) und
  Normal-Offset beim Abtasten (in Schatten-Texeln der Kaskade); 3×3-PCF über Hardware-Vergleich
  (`sampler2DShadow`, Einheit 3), Kernel bleibt in seiner Kachel. Ohne Schattenkarte (Sonne unter dem Boden, z. B.
  im Dungeon, oder Schatten aus) bindet `MeshRenderer` an Einheit 3 eine 1×1-`Depth32F`-Ersatztextur mit
  Vergleichs-Sampler (`bindShadowAtlas`), damit der Treiber nicht jedes Bild warnt (GL #131204/#131222).
- Alpha-getestete Materialien werfen löchrige Schatten (gleiche Alpha-Test-Variante); transparente werfen keine.
- **Seltener neu gezeichnet** (`Engine::shadowRedraw`): Kaskade 1 und 2 jedes Bild, Kaskade 3 jedes 2. und Kaskade 4
  jedes 4. Bild (nie im selben). Dazwischen behält die Kachel ihre Tiefe, schattiert wird mit der Matrix, mit der sie
  gezeichnet wurde (`ShadowMap::beginCascade` löscht nur die eigene Kachel). Hat sich die frische Anpassung um mehr
  als 5 % der Kachel verschoben (Kamera gegangen oder gedreht), wird sofort neu gezeichnet; ebenso nach Weltwechsel
  oder neuer Schattenkarte. Nachteil: Bewegte Werfer in der Ferne (Tiere, NPCs) und der Sonnenstand hängen dort bis
  zu 3 Bilder nach – bei schnellem Flug höchstens in der Ferne sichtbar. Leonberg-Überblick: 31,7 → 23,5 ms je Bild.
- Konfiguration `[render] shadow_cascades`, `shadow_resolution`, `shadow_distance`, `shadow_far_cadence` (seltener
  neu zeichnen, Vorgabe an), `shadow_debug` (Kaskaden einfärben).
- Schatten von Punktlichtern: nicht vorgesehen (Stil: Fackeln ohne Schatten), bei Bedarf später.

### Nebel, HDR und Tonemapping – `PostProcess.hpp`, `common/fog.glsl`, `post.vert/.frag`
```cpp
// Environment: Vec3 fogColor (linear); f32 fogStart = 30, fogDensity (0 = aus)
f32 fogFactor(f32 distance, f32 start, f32 density);          // 1 - exp(-((d - start) * density)²)
f32 fogDensityFor(f32 amount, f32 distance, f32 start);       // Dichte für z. B. 90 % bei 300 m
class SceneTarget { static Result<SceneTarget> create(Device&, u32 w, u32 h);   // RGBA16F + Depth32F
                    Result<void> resize(Device&, u32 w, u32 h); framebuffer(); color(); };
enum class Tonemapper : u8 { Aces, Reinhard, None };
struct PostSettings { Tonemapper tonemapper = Aces; f32 exposure = 1; };
Vec3 tonemap(const Vec3& linear, Tonemapper); Tonemapper tonemapperFromName(name, fallback);
class PostProcess { static Result<PostProcess> create(Device&, ShaderLibrary&);
                    void apply(Device&, const SceneTarget&, u32 w, u32 h, const PostSettings&); };
// Device::readTextureFloat(texture, level) liest Float-Ziele (Tests)
```
- **Frame:** Schattenpass → `SceneTarget` (linear, HDR; wächst mit dem Fenster, minimiert 1×1) mit Hintergrund
  und Meshes → `PostProcess` ins Fenster: Belichtung, Tonemapping, sRGB-Kodierung, leichtes Dithering gegen
  Banding.
- **Tonemapper:** ACES (Narkowicz-Näherung, Standard: filmischer Kontrast, Lichter laufen weich aus), Reinhard
  (neutral), None (abschneiden, zum Vergleich). `[render] tonemap = "aces"|"reinhard"|"none"`, `exposure`.
- **Distanznebel** pro Pixel im Forward-Shader (`applyFog`), damit auch transparente Flächen stimmen und der
  Himmel nicht doppelt vernebelt wird: kein Nebel bis `fogStart` (Standard 30 m), danach exponentiell-quadratisch
  (Standard 90 % bei 300 m). **Nebelfarbe = Horizontfarbe des Hintergrunds**, die Ferne geht in den Himmel über.
  `[render] fog_start`, `fog_density` (0 = aus). Ab M4 liefert die Tageszeit-Kurve Farbe und Dichte; Höhennebel
  (Sümpfe) folgt mit der Atmosphäre (M17).

### Bloom und GPU-Zeitmessung (M17 Teil P1, umgesetzt) – `Bloom.hpp`, `PassTimes.hpp`, `bloom_down/up.frag`
```cpp
struct BloomSettings { bool enabled = true; f32 threshold = 1, knee = 0.5, intensity = 0.12; u32 levels = 5; };
Vec3 bloomPrefilter(const Vec3& color, f32 threshold, f32 knee);   // wie bloom_down.frag (Tests)
class Bloom { static Result<Bloom> create(Device&, ShaderLibrary&);
              Result<void> resize(Device&, u32 w, u32 h, u32 levels);
              void render(Device&, const rhi::Texture& scene, const BloomSettings&);
              const rhi::Texture* result() const; };                   // halbe Größe, linear
struct PostSettings { …; const rhi::Texture* bloom = nullptr; f32 bloomIntensity = 0; };
class rhi::TimerQuery;  Device::createTimerQuery(), beginTimerQuery(q), endTimerQuery(),
                        timerQueryNanoseconds(q) -> std::optional<u64>;   // GL_TIME_ELAPSED
class PassTimes { void begin(Device&, name); void end(Device&); void collect(Device&);
                  const std::vector<PassTime>& times() const; f32 milliseconds(name) const; };
```
- **Bloom:** Abwärtskette aus `levels` halbierten RGBA16F-Stufen (13-Tap-Filter nach Jimenez; die erste Stufe
  lässt nur durch, was über der Schwelle liegt, mit weichem Knie nach Karis), Aufwärtskette mit 3×3-Zeltfilter,
  additiv in die nächstgrößere Stufe. `post.frag` addiert das Ergebnis (halbe Größe, linear gefiltert) mal
  `bloomIntensity` vor Belichtung und Tonemapping. Stärke 0 oder `[render] bloom = false`: kein Pass, das Bild ist
  bytegleich zu vorher.
- **Werte (Entscheidung 1 des Projektinhabers, dezent):** `bloom_threshold` (1,0) und `bloom_intensity` (0,12; nachts
  0,2) je Tageszeit-Schlüssel in `data/environment.toml` (`world::DaySample::bloomThreshold/-Intensity`). Optionen →
  Grafik „Leuchten (Bloom)“.
- **Zeitmessung:** `PassTimes` hält je Pass vier Abfragen im Umlauf, liest fertige Ergebnisse beim nächsten
  `collect` und glättet sie (10 % je Messung). Die Engine misst `scene` (Schatten, Himmel, Szene), `bloom`, `post`;
  das Fenster „Gothar“ zeigt sie, der Benchmark schreibt sie je Aussichtspunkt ins Log.
- **Gemessen** (RTX 3080 Laptop, Debug-Build, 1600×900, Testszene): Bloom 0,17 ms, Post 0,06 ms (Budget Bloom
  ≤ 0,4 ms).
- **Tests:** `tests/render/test_post.cpp` (Knie-Kurve, Glättung), `tests/world/test_day_cycle.cpp` (Werte der
  Tageszeit), GPU `test_post.cpp` (dunkle Szene glüht nicht, ein heller Fleck strahlt in die Umgebung, Stärke 0
  bytegleich, Zeitmessung > 0), `test_engine_render.cpp` (Engine mit und ohne Bloom, Passzeiten).

### Farbkorrektur (M17 Teil P2, umgesetzt) – `Grading.hpp`, `post.frag`
```cpp
struct Grading { f32 temperature = 0, tint = 0, saturation = 1, contrast = 1;
                 Vec3 lift{0}, gamma{1}, gain{1}; f32 vignette = 0; };
struct GradingOverride { std::optional<…> je Feld; };                // [zone.<wert>]
Grading mixGrading(a, b, t);  Grading applyOverride(base, over);
Vec3 gradeLinear(color, g);  Vec3 gradeDisplay(color, g);  f32 vignetteFactor(uv, strength); // wie post.frag
struct PostSettings { …; std::optional<Grading> grading; };          // nullopt: Bild wie vor P2
world::DaySample::grading;  DayCycle::zoneGrading(name) -> const GradingOverride*;
Engine::grading();  Engine::gradingAt(timeOfDay, point);
```
- **Parameter statt LUT (Entscheidung 2):** vor dem Tonemapping auf die lineare HDR-Farbe Weißabgleich
  (Temperatur, Tönung; Helligkeit bleibt), Sättigung, Kontrast um Mittelgrau 0,18; nach dem Tonemapping
  Lift/Gamma/Gain auf die Anzeigefarbe, dann Vignette. Neutral (Vorgabewerte) ändert kein Pixel (± 1 durch Rundung).
- **Tageszeit:** `grading_temperature`, `grading_tint`, `grading_saturation`, `grading_contrast`, `grading_lift/gamma/gain`
  `[r, g, b]` und `vignette` je `[[key]]` in `data/environment.toml`, interpoliert wie die übrigen Werte. Nachts
  kühl und blass, mittags neutral, abends warm mit etwas Kontrast; Vignette überall 0,15 (Entscheidung 4).
- **Zonen (Entscheidung 3):** `[zone.<wert>]` überschreibt einzelne Felder; `<wert>` ist der Wert einer Zone der
  Welt, `innen` gilt für jede indoor-Zone ohne eigenen Eintrag. Reihenfolge music → ambient → indoor (der letzte
  gewinnt), je Typ die kleinste Zone an der Kameraposition. Wechsel blenden über 1,5 s. Geliefert: `innen` (warm,
  Kontrast, Vignette 0,3), `wald` (leicht grün), `kirche` (kühl, heller; wirkt, sobald die Welt-Spur eine
  ambient-Zone `kirche` setzt).
- **Option:** `[render] grading = true`, Optionen → Grafik „Farbstimmung“.
- **Gemessen** (RTX 3080 Laptop, Debug-Build, Benchmark-Testszene): Post 0,05 ms mit, 0,03 ms ohne Farbkorrektur
  (Budget ≤ 0,1 ms).
- **Tests:** `tests/render/test_post.cpp` (neutral = Identität, Weißabgleich hält Helligkeit, Sättigung 0 grau,
  Kontrast um Mittelgrau, Lift/Gamma, Vignette, Mischen/Überschreiben), `tests/world/test_day_cycle.cpp`
  (gelieferte Werte, Zonen, Fehler), `tests/runtime/test_engine_grading.cpp` (Zonen-Vorrang im Testlager),
  GPU `test_post.cpp` (neutral ≈ unverändert, Sättigung 0 grau, warm röter).

### Wasseroberfläche (M17 Teil W1, umgesetzt) – `Water.hpp`, `water.vert/.frag`, `water_copy.frag`
```cpp
enum class WaterQuality { Low, Medium, High };  std::optional<WaterQuality> parseWaterQuality(text);
struct WaterStyle { Vec3 absorption, scatter; f32 waveScale, waveSpeed, waveStrength, flowSpeed,
                    refraction, glint, shininess, shoreFade; };
class WaterStyles { static Result<WaterStyles> parse(toml, source); const WaterStyle& style(kind) const; };
f32 waterFresnel(cosTheta, f0 = 0.02);  Vec3 waterTransmittance(absorption, metres);   // wie water.frag
std::vector<u8> makeWaterNormals(size);                                               // Wellen, im Code erzeugt
struct WaterSurface { Vec3 centre; f32 yaw; Vec2 halfExtents; const WaterStyle* style; };
struct WaterFrame { f32 time; WaterQuality quality; Vec3 sunDirection, sunColor, ambient, skyHorizon, skyZenith,
                    fogColor; f32 fogStart, fogDensity; };
class WaterRenderer { static Result<WaterRenderer> create(Device&, ShaderLibrary&);
                      u32 draw(Device&, const SceneTarget&, const Camera&, span<const WaterSurface>, const WaterFrame&); };
Engine::waterSurfaces(), waterSurfacesDrawn(), waterQuality(), waterStyles();  world::WaterBody::kind
```
- **Ablauf:** Die Engine macht aus jedem `water`-Vob eine Fläche (Oberkante der Box) und zeichnet sie nach der
  opaken Szene und vor den Partikeln. Sichtbare Flächen (Frustum) → bei `medium`/`high` zuerst eine Kopie von Farbe
  und Tiefe des `SceneTarget` (ein Vollbild-Zug in RGBA16F + R32F, nur wenn Wasser sichtbar ist), dann je Fläche ein
  Rechteck aus `gl_VertexID` (kein Vertex-Puffer). Die Fläche schreibt Tiefe (Partikel darunter bleiben verdeckt).
  Der bisherige halbtransparente Platzhalter (eine Instanz je Box) entfällt.
- **Wellen:** eine gekachelte Normalenkarte (128², Summe von Sinuswellen mit ganzzahligen Frequenzen, also nahtlos),
  zwei gegeneinander driftende Lagen in Weltkoordinaten (keine Nähte zwischen überlappenden Boxen); bei `river`
  zusätzlich entlang lokal +X der Box (Vertrag mit welt). Grenze: Wo zwei Flussboxen mit verschiedener Richtung
  aneinanderstoßen, springt die Fließrichtung des Musters.
- **Brechung (leicht):** die Kopie, um die Wellenneigung versetzt (höchstens `refraction` der Bildbreite, mit der
  Wassertiefe über den ersten Meter einblendend), punktweise gelesen; liegt der versetzte Punkt nicht unter
  Wasser (Tiefenvergleich), bleibt der eigene Punkt – nichts über dem Wasser wird hineingezogen.
- **Tiefe:** Weg des Blickstrahls im Wasser aus der Tiefenkopie, Farbe `unten · e^(−absorption·weg)
  + scatter · Licht · (1 − e^(−absorption·weg))`; Uferkante weich über `shore_fade` Meter Wassertiefe (Alpha).
- **Licht:** Fresnel (Schlick, f0 = 0,02) zwischen dem Durchscheinenden und dem gespiegelten Himmel (Horizont- und
  Zenitfarbe wie `background.frag`; bei `high` die Spiegelung, W2), Sonnenglanz nach Blinn-Phong, Nebel wie die Szene.
  Von unten (Tauchen) siehe W3.
- **Daten** `data/water.toml`: `[kind.river]`, `[kind.pond]`, `default = "pond"` (fehlt `kind` oder ist es
  unbekannt, gilt die Vorgabe). Werte nach Entscheidung 5/6: Glems trüb grün-braun (Sicht ca. 4 m), fließt 0,6 m/s;
  Teich dunkel-oliv (ca. 3 m), ruhiger und mit schärferem Glanz.
- **Lokale Lichter und Eigenton (E7-Abnahme, 2026-11-28):** Je Fläche die bis zu `kWaterMaxLights` (8) nächsten
  Punktlichter des Bildes, deren Kugel ihr Rechteck erreicht (`render::waterLights`, `WaterFrame::lights` aus
  `Engine::m_frameLights`): Sie beleuchten die Tiefenfarbe (`scatter`) und glänzen als breiterer Blinn-Phong-Streifen
  (Schärfe `shininess`/10, 24–200; Stärke `glint`) – Kristalle, Fackeln, Laternen spiegeln sich. Neues Feld `glow`
  (Eigenton, linear, unbeleuchtet, Vorgabe 0) und die Art `[kind.grotto]` (klar, blaugrün, leichter Eigenton) für
  Seen unter der Erde. Welten ohne Himmel (`environment`, Dungeon D7b): eine Spiegelung ohne Treffer zeigt den Fels
  im Grundlicht (`ambient` × 0,5) statt des schwarzen Nebels. Leonbergs Außenwasser bei Tag unverändert (Bildvergleich
  Parksee Mittag/Nacht pixelgleich, kein Licht in Reichweite); Bilder `C:\GotharData\review\e7-wasser\`.
- **Qualität:** `[render] water_quality = "low" | "medium" | "high"` (Vorgabe `medium`), Optionen → Grafik
  „Wasserqualität“. `low`: ohne Kopien, die Fläche halbdurchsichtig mit Fresnel und Glanz. `high` dazu die
  Spiegelung (W2, unten).
- **Gemessen** (RTX 3080 Laptop, Debug-Build, 1600×900, Blick über die Glems): `water` 0,07 ms bei `medium`
  (Kopie + Flächen), unter 0,01 ms bei `low`; Passzeit `water` im Fenster „Gothar“ und im
  Benchmark (Budget ≤ 0,6 ms bei sichtbarem Fluss, `low` ≤ 0,3 ms).
- **Tests:** `tests/render/test_water.cpp` (Fresnel, Absorption, nahtlose Wellen, Wasserarten und Fehler, gelieferte
  Werte: Sichtweiten), GPU `test_water.cpp` (tieferes Wasser dunkler, Ufer ohne Sprung, Brechung versetzt nur unter
  Wasser, ohne Wellen kein Versatz, `low` ohne Kopien, außer Sicht nichts gezeichnet, Punktlicht glänzt und
  beleuchtet, fernes Licht nichts, `glow` hebt an), `test_engine_render.cpp`
  (Teich im Testlager über den Wasser-Pass, Vorgabe-Art, Qualität aus den Einstellungen).

### Spiegelung auf dem Wasser (M17 Teil W2, umgesetzt) – `water.frag`
```cpp
inline constexpr u32 kReflectionSteps = 32;  inline constexpr f32 kReflectionDistance = 80.0f;  // Water.hpp
```
- **Screen-Space-Reflexion** nur bei `water_quality = "high"`, im Wasser-Shader selbst (je Wasserpixel, volle
  Auflösung) statt eines eigenen Passes in halber Auflösung wie im Plan: Das spart Ziel-Texturen und einen
  Zusammensetz-Schritt, und der Strahl läuft nur dort, wo Wasser zu sehen ist; gemessen unter dem Budget (unten).
- **Strahl:** vom Wasserpunkt entlang der an der gewellten Normale gespiegelten Blickrichtung, 32 Schritte, quadratisch
  wachsend bis 80 m (kurze Schritte nahe am Wasser), je Pixel leicht versetzt gegen Streifen. Jeder Punkt wird
  aufs Bild projiziert und mit der Tiefenkopie verglichen (Blicktiefe): liegt er dahinter, aber weniger als eine
  Dicke (0,3 m bzw. 10 % des Weges), ist es ein Treffer, verfeinert mit 5 Schritten Binärsuche; liegt er weiter
  dahinter, ist der Weg verdeckt.
- **Rückfall und Rand:** Verlässt der Strahl das Bild, geht er hinter die Kamera oder trifft nichts, bleibt der Himmel
  aus W1. Treffer nahe am Bildrand (8 % der Bildgröße) und am Ende des Strahls blenden weich zum Himmel aus. Was nicht
  auf dem Bild ist, spiegelt sich nicht (Grenze des Verfahrens; Rückfall-Proben je Zone wären die spätere Ergänzung,
  siehe „Spiegelnde Fenster“).
- **Spielgefühl (Entscheidung 6):** Die Wellen verzerren die Spiegelung; der ruhige Teich (`wave_strength` 0,1)
  spiegelt klarer als die Glems (0,18). Das Wasser selbst steht nicht in der Tiefenkopie und spiegelt sich daher
  nicht in sich.
- **Gemessen** (RTX 3080 Laptop, Debug-Build, 1600×900, Blick die Glems entlang mit viel Wasser im Bild): `water` 0,87 ms
  bei `high` gegen 0,16 ms bei `medium` (zwei Läufe mit verschieden hoher Szenenzeit, die Karte taktet; der Anteil der
  Spiegelung liegt etwa bei 0,4–0,7 ms, Budget ≤ 0,8 ms). Im Release-Build kleiner.
- **Tests:** GPU `test_water.cpp`: eine helle Wand über dem Wasser erscheint bei `high` im Wasser, bei `medium` und
  ohne Wand bleibt der Himmel.

### Unter Wasser (M17 Teil W3, umgesetzt) – `post.frag`, `water.frag`
```cpp
struct Underwater { Vec3 absorption, fogColor; f32 distortion = 1, time; Mat4 inverseProjection; };
Vec3 underwaterColor(color, water, metres);           // wie post.frag
struct PostSettings { …; std::optional<Underwater> underwater; };
const WaterBody* world::WaterBodies::submergedIn(point);  Engine::cameraWater(), postSettings();
void audio::AudioSystem::setBusMuffle(Bus, amount);  f32 busMuffle(Bus);
```
- **Wann:** Die Kamera liegt unter der Oberfläche einer Wasser-Box (`submergedIn`: unter der Oberkante, über dem
  Boden, in der Grundfläche; bei Überlappung die höchste Oberfläche). Die Wasserart der Box liefert die Werte.
- **Bild (Entscheidung 7):** im Post-Pass je Pixel nach seiner Entfernung (aus der Tiefe) getönt und vernebelt:
  `farbe · e^(−absorption·d) + wasserfarbe · (1 − e^(−absorption·d))`, Wasserfarbe = `scatter` mal Himmels- und
  Sonnenlicht (wie die Tiefenfarbe der Oberfläche). Sicht eigener Wert `underwater_visibility` (Projektinhaber 2026-11-07: Teich 8 m, Glems
  10 m; `absorption` wird so skaliert, dass der klarste Kanal dort 2 % behält – Farbton gleich, die Oberfläche von
  oben unverändert, `underwaterAbsorption`); grün-blau
  aus den Absorptionswerten. Leichtes Wabern (Bildversatz höchstens 0,4 %), abschaltbar. Kein Bloom unter Wasser
  (die Sonne darüber glüht sonst durch). Kaustik zunächst aus.
- **Oberfläche von unten:** im Snell-Fenster (etwa 48,6° um die Senkrechte, weich zwischen 44° und 50°, von den
  Wellen bewegt) scheint die Welt darüber durch (Kopie der Szene, bei `low` der Himmel), außerhalb spiegelt sie
  das Wasser (Totalreflexion, vereinfacht als Wasserfarbe); der Post-Pass vernebelt sie nach der Entfernung.
- **Ton:** Musik- und Umgebungs-Bus werden über einen Tiefpass gedämpft (`setBusMuffle`, 0,85), solange die Kamera
  unten ist. Ein offener Bus hat keinen Filter im Signalweg (klingt genau wie vorher).
- **Option:** `[render] underwater_distortion = true`, Optionen → Grafik „Unterwasser-Verzerrung“.
- **Tests:** `tests/world/test_water.cpp` (Kamera knapp unter/über der Oberfläche, Boden, Überlappung),
  `tests/render/test_post.cpp` (Farbe nah/fern), `tests/audio/test_audio.cpp` (gedämpfter Bus verliert die Höhen,
  offen wieder wie vorher), GPU `test_post.cpp` (nah kaum verändert, fern Wasserfarbe, über Wasser unverändert),
  `test_engine_render.cpp` (Kamera im Teich: Unterwasser-Bild, kein Bloom, Musik und Umgebung gedämpft; darüber
  nicht).

### Umgebungsverdeckung mit Tiefen-Vorpass (M17 Teil P3, umgesetzt) – `Ssao.hpp`, `ssao.frag`, `ssao_blur.frag`
```cpp
struct SsaoSettings { f32 radius = 0.8f, strength = 1.5f; };  std::vector<Vec3> ssaoKernel(count);  // 12 Proben
class Ssao { static Result<Ssao> create(Device&, ShaderLibrary&); Result<void> resize(Device&, u32 w, u32 h);
             void render(Device&, const rhi::Texture& depth, const Camera&, const SsaoSettings&);
             const rhi::Texture* result() const; };                  // R8, halbe Größe, 1 = offen
MeshRenderer::drawDepthBatched(device, items, camera);  MeshRenderer::setAmbientOcclusion(texture);
TerrainRenderer::drawDepth(device, camera);  inline constexpr rhi::DepthBias kPrepassBias{-2, -1};
Environment::ambientOcclusion, viewportTexel;  GpuLighting::aoParams;  Engine::ssaoEnabled(), ssao()
```
- **Nur wenn an** (`[render] ssao`, Vorgabe `false`, Entscheidung 8; Optionen → Grafik „Umgebungsverdeckung (SSAO)“):
  Ohne SSAO läuft weder Vorpass noch SSAO; der Ablauf ist der von vorher (kein Mehraufwand).
- **Tiefen-Vorpass:** nach den Schatten das Gelände und die gestapelten Objekte (sichtbare Instanzen und Gegenstände,
  Mehrfachzeichnen) nur in die Tiefe, mit den Schatten-Shadern und eigenen Pipelines (Reverse-Z, `GreaterEqual`).
  Statt `GL_EQUAL` liegt die Vorpass-Tiefe um einen kleinen Versatz (`kPrepassBias`) weiter hinten: Hauptpass und
  Vorpass rechnen die Position mit verschiedenen Shadern, ein Gleichheitstest gäbe Löcher; mit dem Versatz zeichnet
  der Hauptpass (`GreaterEqual`) dieselben Flächen wieder, Verdecktes fällt weiter weg. Figuren (Held, Kreaturen,
  NPCs) und Durchscheinendes sind nicht im Vorpass; Figuren nehmen und geben keine Verdeckung (`#ifndef SKINNED`).
  Nur mit Mehrfachzeichnen (`render.multi_draw`, Vorgabe „auto“: an außer auf Intel-GPUs).
- **SSAO:** halbe Auflösung aus der Tiefe, Normale aus der Tiefe (je Achse der flachere Nachbar), 12 Proben in der
  Halbkugel (`ssaoKernel`, nahe der Mitte dichter), je Pixel gedreht; eine Probe zählt, wenn die Szene davor näher
  liegt, gewichtet nach Entfernung (keine dunklen Säume um weit vorn stehende Dinge). Danach eine tiefenabhängige
  4×4-Unschärfe. `[render] ssao_radius` (0,8 m) und `ssao_strength` (1,5).
- **Anwendung:** `common/lighting.glsl` dämpft **nur das Umgebungslicht** (`aoParams.x`, Textur an Einheit 8); Sonne
  und Punktlichter bleiben. Wirkt daher vor allem im Schatten und in Innenräumen: Mauerfüße, unter Vorsprüngen,
  Fensterlaibungen, Ecken.
- **Passzeiten:** mit SSAO misst die Engine `scene` (nur noch Schatten), `depth` (Vorpass), `ssao`, `shading`
  (Hauptpass); ohne wie bisher `scene`. Mit spiegelnden Fenstern davor `probes` (Würfelseiten der Reflexions-Proben,
  nur wenn die Welt Glas hat und die Stufe `medium`/`high` ist) und danach `glass` (Kopie des Bildes für die
  Bildraum-Spiegelung, nur `high`).
- **Tests:** GPU `test_ssao.cpp` (Proben in der Halbkugel; eine Stufe in der Tiefe verdunkelt die Wand daneben, eine
  freie Wand bleibt offen), `test_engine_render.cpp` (aus: kein `depth`/`ssao`-Pass; an: beide und ein Ergebnis).
  Der Vorpass allein ändert das Bild nicht (Prüfbild mit `ssao_strength = 0` gegen aus: 0,004 % der Pixel weichen ab).
### Regen (M17 Wetter, Teil R, umgesetzt) – `Rain.hpp`, `rain.vert/.frag`
```cpp
enum class RainQuality { Low, Medium, High };  parseRainQuality(text);  u32 rainStreaks(quality); // 4 000/12 000/24 000
struct RainFrame { f32 rain; Vec2 wind; f32 time; Vec3 light; RainQuality quality; };
Mat4 rainMapViewProjection(centre);  kRainMapRadius = 32 m, kRainMapHeight = 120 m
class RainRenderer { static Result<RainRenderer> create(Device&, ShaderLibrary&, u32 mapSize = 512);
                     bool mapStale(eye); void beginMap(Device&, eye); void endMap(); void invalidateMap();
                     u32 draw(Device&, const Camera&, const RainFrame&); };
Engine::rainStreaksDrawn(), rain(), rainSound();  Environment::shadowStrength (Lighting-Block shadowExtra.z)
```
- **Regenschleier:** Striche aus `gl_InstanceID` und Zeit im Vertex-Shader, ohne CPU-Simulation und ohne
  Vertex-Puffer; ortsfest (jeder Tropfen hat seinen Platz in einer Kiste von 40 × 24 × 40 m um die Kamera, die beim
  Gehen umklappt), schräg nach dem Wind (Richtung und Stärke aus der Lage, Teil W), 8 m/s, 0,45 m lang,
  additiv und schwach, nah und fern ausgeblendet. Anzahl = `rainStreaks(Qualität) · rain`.
- **Regenkarte (Draufsicht-Tiefe):** 512² über 64 × 64 m, Gelände und feste Instanzen von oben mit den
  Schatten-Shadern (Tiefe 0 oben .. 1 unten). Neu nur, wenn die Kamera mehr als 8 m weiterzieht oder sich die
  Instanzen ändern. Tropfen unter der obersten Fläche (Dach, Torbogen, Marktstand) werden verworfen.
- **Spritzer** (`medium`, `high`): kleine Ringe, je 0,45 s an einem neuen Ort im Umkreis von 10 m, auf der obersten
  Fläche aus der Regenkarte (auch auf Dächern).
- **Ton:** eigene Ebene `amb_rain` über dem Zonen-Ambiente, lauter mit dem Regen; in einer `indoor`-Zone
  `amb_rain_roof` (dumpfes Trommeln). Platzhalter aus `tools/audio` (`gothar-audio placeholders amb_rain`).
- **Optionen:** `[render] weather` (aus: kein Regen zu sehen, die Lage läuft weiter), `rain_quality` (low/medium/high);
  Optionen → Grafik „Wetter“, „Regenqualität“.
- **Gemessen** (RTX 3080 Laptop, Debug-Build, 1600×900, Marktplatz): `rain` 0,04 ms bei `high` und Regen, 0,10 ms bei
  Starkregen (24 000 Striche · 0,9 und Spritzer); die Regenkarte nur in Frames mit Erneuerung (Budget ≤ 0,5 ms bzw. 0,8 ms).
- **Wasser:** Regenringe auf jeder Wasserfläche (`water.frag`, `WaterFrame::rain`): je Zelle von 0,7 m (zwei
  versetzte Lagen) ein Tropfen, dessen Ring sich in seinem Takt auf 0,35 m weitet und vergeht; die Neigung zeigt vom
  Ringmittelpunkt weg und mischt sich zu den Wellen. Unter Wasser keine Striche; die Regen-Ebene liegt im Bus
  `ambient` und klingt dort durch den Unterwasser-Tiefpass (W3) gedämpft.
- **Noch nicht:** nasse Flächen (Teil N).
- **Tests:** `tests/render/test_rain.cpp` (Stufen, Projektion der Karte), GPU `test_rain.cpp` (Striche im Freien,
  keine unter einem Dach, keine ohne Regen), `test_engine_render.cpp` (Regen nur bei Regen und `weather = true`,
  Karte gezeichnet; unter Wasser keine Striche, Regen gedämpft), GPU `test_water.cpp` (Regenringe kräuseln eine
  ruhige Fläche), `tests/runtime/test_engine_weather.cpp` (Regen-Ebene folgt der Lage),
  `tests/render/test_lighting.cpp` (Schattenstärke im Lighting-Block).

### Nasse Oberflächen (M17 Wetter, Teil N, umgesetzt) – `common/lighting.glsl`, `mesh.frag`, `terrain.frag`
```cpp
world::WeatherSample::wetness;  world::Weather::settle();          // Nässe 0..1, --weather: schon nass
Environment::wetness, hasRainMap, rainMapViewProjection, puddles;   GpuLighting::rainMapViewProjection, wetParams
MeshRenderer::setRainMap(texture);                                  // Einheit 9, die Regenkarte aus Teil R
```
- **Nässe** (`world::Weather`): steigt im Regen (bei mäßigem Regen in etwa 10 Spielminuten auf 1, bei Starkregen
  schneller), trocknet danach in etwa einer Spielstunde. Sie läuft mit der Spielzeit (auch bei Zeitsprüngen) und steht
  im Spielstand (`weather.wetness`, additiv; ältere Stände: trocken). `--weather=<lage>` beginnt, als hätte es schon
  geregnet.
- **Wo:** nur draußen. Mit Regenkarte: ein Punkt (um 0,3 m entlang der Normale hinaus versetzt, damit eine Wand an
  ihrer eigenen Oberkante vorbeisieht) unter der obersten Fläche bleibt trocken – unter Dächern, Vordächern, in Toren
  und unter Marktständen. Ohne Karte: nicht in Innenzonen. Nach oben zeigende Flächen werden voll nass, Wände zu 35 %.
- **Aussehen (`wetSurface`):** Grundfarbe dunkler (×0,6 bei voller Nässe, Wasser in den Poren), dazu ein Glanz: der
  Himmel (Horizontfarbe) nach Fresnel und ein Sonnenglanz, nur auf nach oben zeigenden Flächen. Ohne Nässe wird nichts
  gerechnet, das Bild bleibt wie vorher. Figuren werden mit nass (sie stehen im Regen).
- **Pfützen** (Regenqualität `high`, Entscheidung 9): Rauschflecken auf flachem Boden (Normale nahezu senkrecht), die
  ab halber Nässe wachsen; dort dunkler (×0,5), flach, mit gedämpfter Spiegelung des Himmels und scharfem Glanz. Die
  Spiegelung des Himmels ist auf 0,6 der eigenen beleuchteten Farbe begrenzt (`wetSheen`): nasser Boden wird nie heller
  als trocken, Pfützen bleiben dunkler als der nasse Boden (Koordinator, Durchsicht von #390). Sie
  trocknen mit der Nässe ab (etwa eine Spielstunde, Entscheidung 9).
- **Noch nicht:** Material-Rauheit (alle Materialien gleich; die Vorgabe je Material-Gruppe folgt, wenn welt und
  figuren sie setzen), SSR in Pfützen.
- **Tests:** `tests/world/test_weather.cpp` (Nässe steigt und trocknet, im Snapshot, `settle`),
  `tests/render/test_lighting.cpp` (Werte im Lighting-Block, trocken = 0), GPU `test_lighting.cpp` (nass dunkler,
  trocken unverändert), `tests/save/test_game_state.cpp` (Nässe im Spielstand).

### Gewitter (M17 Wetter, Teil G, umgesetzt) – `Weather.hpp` (`Lightning`, `LightningStorm`), Engine
```cpp
struct Lightning { f64 start; f32 distance, azimuth; u32 flickers; };
f32 thunderDelay(metres);  f32 lightningBrightness(seconds, flickers);  f32 lightningStrength(distance);
class LightningStorm { std::optional<Lightning> step(gameMinutes, perMinute, now); };   // Poisson, deterministisch
Engine::lightningCount(), lastLightning(), lightningNow(), lastThunderDelay();  Lua lightning(distance?)
```
- **Blitze:** zufällig mit `lightning` Blitzen je Spielminute der Lage (Gewitter 0,15: etwa alle 7 Spielminuten,
  knapp 30 Echtsekunden), je Blitz eine Entfernung von 300 bis 3000 m (nahe seltener), eine Richtung und ein bis drei
  Aufflackern in etwa 0,25 s (die späteren schwächer). Deterministisch aus dem Startwert.
- **Licht (Entscheidung 8: deutlich, nicht grell):** für die Dauer des Blitzes heller – Himmelslicht und Bodenlicht,
  Nebel- und Himmelsfarbe –, nahe Blitze stärker (`lightningStrength`); den Rest macht der Bloom.
- **Blitzstrahl** (Koordinator, nach #393): nur bei nahen und mittleren Blitzen (unter 1800 m), für die Dauer des
  Aufflackerns, am Himmel in Blitzrichtung vom Horizont aufwärts (je näher, desto höher), gezackt aus Rauschen mit
  schwachem Schein; im Himmels-Shader (`background.frag`, `uBolt`), also nur, wo Himmel zu sehen ist. Keine
  Lichtquelle in der Szene (die Aufhellung oben genügt).
- **Donner:** `thunder_near` (unter 1000 m: Krachen und Rollen) bzw. `thunder_far` (Grollen), um Entfernung / 343 m/s
  verzögert (1–9 s) auf der Uhr des Mischers, leiser mit der Entfernung; im Bus `ambient` (unter Wasser gedämpft).
  Platzhalter aus `tools/audio`.
- **Lua:** `lightning(distance?, direction?)` – ein Blitz jetzt (Story, Prüfbilder), auch ohne Gewitter; Vorgabe
  800 m, Richtung in Grad wie `yaw` (0 = -Z, positiv nach links).
- **Tests:** `tests/world/test_weather.cpp` (Verzögerung, Aufflackern, Häufigkeit und Entfernungen, deterministisch),
  `tests/runtime/test_engine_weather.cpp` (Gewitter blitzt, Regen nicht; `lightning()` hellt sofort auf, Donner nach
  Entfernung / 343).

### Wind (M17 Wetter, Teil W, umgesetzt; Vertrag vereinbart 2026-11-07) – `Wind.hpp`, `common/wind.glsl`
```cpp
enum class asset::WindKind { None, Trunk, Leaves, Grass, Cloth, Hanging };  parseWindKind(text); windKindName(kind);
asset::MaterialInfo::wind, windStrength (0..2, Vorgabe 1), windPivot          // aus glTF extras, .g7mesh v4
struct WindFrame { Vec2 direction; f32 strength, gusts, time; };            // je Frame, aus der Wetterlage
struct WindBend { WindKind kind; f32 strength, foot, height; Vec3 pivot; u8 hinge; };  // je Material
WindBend windBend(material, modelBounds);  f32 windAt(frame, xz);  f32 windWeight(bend, y);
Vec3 windBent(frame, bend, model, modelPosition);  Vec3 windVelocity(frame, position);   // = Shader-Formeln
MeshRenderer::setWind(frame);  ParticleSystem::setWind(frame);  EmitterDef::wind;  world::windDirection(clock)
Engine::windNow(), windEnabled();  WeatherSample::windDirection
```
- **Markierung (Vertrag):** je glTF-Material `extras.wind` = `trunk` (steif, oben leichtes Schwanken), `leaves`
  (Äste und Blattflattern), `grass` (biegt vom Fuß, stark), `cloth` (Fahnen, Wimpel), `hanging` (schwingt um den
  Aufhängepunkt); `extras.wind_strength` 0..2 (Vorgabe 1, außerhalb begrenzt); `extras.wind_pivot` [x, y, z] im
  Modellraum (sonst der Ursprung). Ohne Markierung bleibt ein Material still (Häuser, Mauern, Mobs, `hedge_box`,
  `bush_box`; an den Zunftschildern Wandplatte, Arm und Strebe, Material `iron_bracket`). Kleidung nicht
  (Entscheidung 7). Unbekannte oder fehlerhafte Werte: Warnung, das Material bleibt still bzw. nimmt die Vorgabe.
- **Laden und Kochen:** `asset::loadGltf` liest die Extras aus dem glTF-JSON (nlohmann-json, `GltfExtras.cpp`);
  `.g7mesh` Version 4 hängt je Material Art, Stärke und Drehpunkt an (ältere Dateien: alles still).
  `g7-cook` Version 5 kocht deshalb einmal alles neu.
- **Gewicht je Vertex** im Vertex-Shader aus der Höhe im Modellraum: 0 am Fuß (kleinstes y der Grenzen des
  **ganzen Modells**, auch bei `forest_clump`), 1 an der Spitze; `trunk`/`leaves` quadratisch, `grass`/`cloth`
  linear, auf 0..1 begrenzt (Stämme reichen 0,3 m unter den Boden). Fuß und Höhe stehen beim Material
  (`MaterialSet::create` aus `MeshData::bounds`), also kein neues Vertex-Attribut.
- **Ausschläge bei vollem Wind** (`strength` 1, mal `wind_strength`), in Windrichtung, mit der Weltgröße der Instanz
  skaliert: Bäume an der Spitze höchstens 4 % ihrer Höhe (Schwanken 0,75–1 mit Phase je Instanz aus ihrer Lage),
  Blätter wie der Stamm an derselben Stelle plus etwa 3 cm Flattern; Gras 25 % (Phase je Halm aus der Lage),
  Stoff 15 % plus seitliches Flattern. `hanging`: starr um den Drehpunkt gedreht, bis 30°, der untere Rand schwingt
  mit dem Wind; der Ausschlag wächst so mit (pivot_y − y) wie im Vertrag; Normalen und Tangenten drehen mit.
  **Scharnier** (`WindBend::hinge`, Engine-Detail, kein Vertragsteil): ist das Modell in einer waagrechten Richtung
  mehr als doppelt so lang wie in der anderen (Zunftschild mit Arm entlang +Z), dreht es nur um diese Achse, und nur
  der Wind quer zum Schild bewegt es (Wind längs des Arms: still); sonst pendelt es frei (Achse quer zum Wind). Schatten, Tiefen-Vorpass und Regenkarte biegen gleich (`shadow.vert`).
- **Globaler Wind** (`WindFrame`, Uniform-Block `Wind`, Bindung 4, einmal je Frame): Richtung aus
  `world::windDirection(clock)` – meist aus Westen, dreht über einige Spielstunden um bis zu etwa 45° hin und her,
  hängt nur von der Spielzeit ab (nach dem Laden gleich); Stärke und Böigkeit aus der Wetterlage (`wind`, `gusts`
  in `weather.toml`: klar 0,15 als leichte Brise, Regen 0,45, Gewitter 0,8; Entscheidung 5). **Böen:** Rauschen
  über Ort und Zeit (Zellen von etwa 30 m, ziehen mit 6 m/s in Windrichtung), Stärke · (1 ± 1,5 · gusts), auf
  0..1 begrenzt; je Instanz an ihrem Ursprung ausgewertet, damit ein Baum als Ganzes schwankt.
- **Partikel:** `wind` in `data/fx/*.toml` (0..10, Vorgabe 0) – die Teilchen treiben mit bis zu 4 m/s · Böenstärke
  · Faktor; Rauch 1, Feuer und Fackel 0,3, Magie 0. Der Regen fällt schräg in Windrichtung.
- **Option:** `[render] wind` (an; Optionen → Grafik „Wind“): aus = Stärke 0, Vegetation, Schilder und Rauch stehen
  still.
- **Batching:** Materialien mit Wind haben die Biegewerte im Gruppenschlüssel (eigene Gruppe je Modell); stille
  Materialien bündeln wie bisher. Culling-Grenzen bleiben die unbewegten (Ausschläge höchstens einige Dezimeter).
- **Tests:** `tests/render/test_wind.cpp` (Biegung aus Markierung und Grenzen, Böen im Rahmen und
  deterministisch, Gewicht, Ausschläge je Art, starres Schwingen, Scharnier der Schilder, still ohne Wind, Rauch
  treibt), `tests/asset/
  test_material.cpp` (Extras gelesen, Fehler still), `test_mesh_file.cpp` (Version 4, Version 3 still),
  `tests/world/test_weather.cpp` (Windrichtung), GPU `test_wind.cpp` (die Spitze eines Testmodells bewegt sich
  mit dem Wind, der Fuß nicht; ohne Wind und unmarkiert steht alles still; Mehrfach-Zeichnen und Tiefen-Pass
  biegen gleich), `test_engine_render.cpp` (Wind folgt der Lage, aus in den Einstellungen).

### Spiegelnde Fenster (M17 Fenster, Teile F1, F1b, F2 und F3 umgesetzt; Plan unten) – `Glass.hpp`, `ReflectionProbes.hpp`, `ScreenHistory.hpp`, `common/glass.glsl`, `common/ssr.glsl`
```cpp
enum class asset::GlassPattern { Bullseye, Diamond, Plain };  parseGlassPattern(text); glassPatternName(p);
asset::MaterialInfo::glass, glassTint (Vorgabe kDefaultGlassTint), glassPattern   // aus glTF extras, .g7mesh v5
enum class WindowReflections { Off, Low, Medium, High };  parseWindowReflections(text); windowReflectionsName(q);
f32 glassFresnel(cosTheta);                 // Schlick f0 0,04, höchstens 0,5 (= Shader)
struct GlassLook { bool enabled; GlassPattern pattern; Vec3 tint; };  Material::glass
Environment::skyZenith, windowReflections   // im Lighting-Block: vec4 skyZenith (w = Stufe 0..3)
f32 windowsAwake(hours);  f32 windowGlowNight(sunHeight);   // F1b
Environment::windowsAwake, windowGlowNight, glassTime        // im Lighting-Block: vec4 glassGlow
```
- **Markierung (Vertrag mit welt, freigegeben 2026-11-23):** glTF-Material mit `extras.glass = true` (Name frei,
  Vorschlag `window_glass`), optional `extras.glass_tint` [r, g, b] 0..1 (Vorgabe leicht grünlich 0,86/0,95/0,88,
  außerhalb begrenzt) und `extras.glass_pattern` = `bullseye` (Vorgabe), `diamond` oder `plain`. Fehlerhafte Werte:
  Warnung, Vorgabe (kein Glas bzw. Vorgabe-Tönung/-Muster). Bis welt liefert: Testmodell
  `assets/source/testscene/glass/window_glass.gltf` (Wand mit drei Fenstern, je Muster eines; erzeugt von
  `make_window.py`, steht in der Testszene bei z 17 zum Feuer hin).
- **Laden und Kochen:** `GltfExtras.cpp` liest Wind und Glas in einem Durchgang (`readMaterialExtras`); `.g7mesh`
  Version 5 hängt je Material Glas, Muster und Tönung an; `g7-cook` Version 8 kocht einmal alles neu.
- **Stufe A (`mesh.frag`, Zweig nur für Glas und nur mit `window_reflections` ≠ `off`):** Die Scheibe ist die dunkle
  Grundfarbe des Materials (dahinter der Raum), darüber der gespiegelte Himmel nach Fresnel (Schlick, f0 0,04:
  frontal etwa 4 %, schräg höchstens 50 %; Entscheidung 1) – Horizont = Nebelfarbe, Zenit = `Sky::zenith`, unter dem
  Horizont dunkler (Straße, Häuser gegenüber) –, getönt mit `glass_tint`, und der Sonnenglanz (vom Sonnenschatten
  verdeckt). Nachts ist der Himmel dunkel, die Scheiben spiegeln kaum. Nasse Scheiben (Nässe aus Teil N) glänzen
  stärker (Entscheidung 10). Von innen (Rückseite) milchig hell nach dem Tageslicht, ohne Spiegelung (Entscheidung 6).
- **Scheiben (Entscheidung 2):** in der Ebene der Scheibe aus der Weltlage: Butzen 12 cm, in Reihen versetzt, je
  Scheibe eine Wölbung und eine kleine Schräglage, Bleirute in den Zwickeln; Rauten 10 × 14 cm zwischen Bleiruten,
  jede leicht verkippt; alle mit langsamer Welligkeit. Blei ist stumpf und dunkel.
- **Option:** `[render] window_reflections` = `off`, `low`, `medium` (Vorgabe), `high`; im Menü Grafik
  „Fensterspiegelung“ (aus/niedrig/mittel/hoch). `off` zeichnet Glas wie jedes
  Material (bytegleich zu vorher). `medium` zeichnet Stufe A mit den Reflexions-Proben (F2), `high` dazu die
  Bildraum-Spiegelung (F3).
  Der Menüeintrag kommt mit dem Abschluss-Teil.
- **Batching:** Glas-Materialien haben Muster und Tönung im Gruppenschlüssel; andere Materialien bündeln wie bisher.
  Schatten und Tiefen-Vorpass behandeln Glas wie jedes undurchsichtige Material.
- **Warmer Schimmer nachts (F1b, Entscheidung 4):** Hinter der Scheibe brennt Licht, warm (Kerze, Herd), durch die
  Scheibe gestreut (jede Butze anders, wo sie sich zum Auge wölbt am hellsten), unten im Raum etwas heller, mit
  leichtem Flackern; der Spiegel liegt darüber wie am Tag. Zwei Quellen:
  - **Räume der Welt** (Innenzonen nahe der Kamera, dieselben 32 wie fürs Umgebungslicht): Liegt 40 cm hinter der
    Scheibe ein Raum, leuchtet sie nach dessen Punktlichtern hinter der Scheibe (die Lichter des Objekts, höchstens
    8); ohne brennendes Licht bleibt sie dunkel. Ein Licht vor dem Fenster (Straße) zählt nicht.
  - **Alle übrigen Häuser:** zufällig je **Fensterreihe** (Haus = Ursprung des Modells, Geschoss je 2,8 m, Seite
    nach der Normalen), leuchtend, wenn ihre Zahl unter dem Anteil der noch Wachen liegt (`windowsAwake`: abends um
    19 Uhr 55 %, um Mitternacht 8 %, gegen 3 Uhr 4–5 %, vor Sonnenaufgang wieder 25–30 %); die Helligkeit
    schwankt etwas je Reihe.
  - **Sichtbar nach der Dunkelheit** (`windowGlowNight` aus der Sonnenhöhe: ab 0,12 über dem Horizont einblendend,
    voll ab −0,08); am Tag keiner. Welten mit eigener Umgebung (Dungeon) haben keinen.
  - Grenze: Ein begehbares Haus außerhalb der 32 nächsten Räume gilt als „übriges Haus“; kommt man näher, entscheiden
    seine Lichter (die Reihe kann dabei umspringen).
- **Reflexions-Proben (F2, Stufe B; `medium`, `high`)** – `ReflectionProbes.hpp`, `runtime/EngineProbes.cpp`:
  ```cpp
  placeReflectionProbes(junctions, segments, {spacing 20, height 2.5, merge 10});  // deterministisch
  struct ReflectionProbe { Vec3 position; AABB box; };   probeFaceCamera(position, face, range);
  kProbeFaceForward/kProbeFaceUp (6 Seiten, x = cross(forward, up), = glass.glsl)
  ProbeSchedule { setProbes; invalidate; update(eye, budget, faces); faceDone; shaderProbes; slotsUsed/Ready; }
  ReflectionProbes::create(device, {faceSize 64, slots 96, radius 80, range 60}); beginFace/endFace; atlas();
  Environment::probes, probeParams  // im Lighting-Block: vec4 probeParams, je 32 probeCenter/BoxMin/BoxMax
  MeshRenderer::setReflectionProbes(atlas)   // Einheit 10, nur Glas liest sie
  Engine::reflectionProbes(), probeSchedule(), probeFacesLastFrame()
  ```
  - **Platzierung** beim Laden der Welt (nach ihrer Kollision): zuerst die Kreuzungen des Wegnetzes (≥ 3 Nachbarn),
    dann alle 20 m entlang jeder Kante, verworfen, wenn näher als 10 m an einer schon gesetzten; 2,5 m über dem Weg.
    Punkte in Räumen zählen nicht. Welten ohne Wegnetz (Testszene): ein 20-m-Raster über der Szene auf dem Boden.
    **Marker (Frage 9, optional, Vertrag mit welt):** Ein Vob mit dem Namen `VOB_PROBE_<frei>` (beliebiger Typ) ist
    eine Probe genau an seiner Stelle; sie kommt vor den Wegnetz-Proben, Kreuzungen und Wegpunkte im Umkreis von
    10 m entfallen. Mit Markern gibt es kein Raster.
  - **Einflusskasten:** je Probe Strahlen entlang ±X/±Z bis zur ersten Wand (höchstens 25 m), nach oben bis 8 m, nach
    unten bis 0,5 m unter den Weg – die Fassaden der Straße für die Parallaxen-Korrektur.
  - **Atlas** statt Cubemap-Array (das RHI kennt keine Cubemaps): RGBA16F 3072 × 768 (8 Plätze je Zeile, je 6 Seiten
    64²) plus Tiefe Depth32F = 28 MB; keine Mips (die Scheiben streuen ohnehin). Sie entsteht erst mit `medium`/`high`
    und wird bei `low`/`off` freigegeben.
  - **Plätze:** Die bis zu 96 Proben im Umkreis von 80 m um die Kamera, die nächsten zuerst; weiter entfernte geben
    ihren Platz ab. **Zeichnen:** eine Würfelseite je Bild, nächste Probe zuerst (eine neue Welt: die 4 nächsten
    sofort); alle neu alle 10 Spielminuten und wenn sich Himmel oder Sonne (Wetter) merklich ändern – bis dahin gilt
    das alte Bild. Eine Seite zeigt Himmel, Gelände und Gebäude (gröbste Detailstufe, nichts unter 1,5 m, keine
    Möbel in Räumen, keine Figuren, Partikel, Wasser, Gras) bis 60 m, mit Sonne und Schatten des Bildes, ohne
    Punktlichter; das Glas darin spiegelt nur den Himmel.
  - **Im Glas:** Der Shader bekommt die bis zu 32 fertigen Proben nächst der Kamera und nimmt je Pixel die zwei
    nächsten (Abweichung vom Plan: je Pixel statt je Instanz – Gruppen bleiben gleich, Übergänge weich): Richtung mit
    Kasten-Parallaxe, halb und halb, wo beide gleich nah sind, die nähere allein ab 60 % des anderen Abstands; ab 25 m
    Abstand zur nächsten Probe blendet das Bild bis 45 m in den Himmel allein über.
- **Bildraum-Spiegelung (F3, Stufe C; `high`)** – `ScreenHistory.hpp`, `common/ssr.glsl`:
  ```cpp
  class ScreenHistory { create(device, shaders); capture(device, color, depth, camera); invalidate(); valid();
                        color(); depth() /*R32F*/; camera(); }
  kGlassSsrSteps = 16; kGlassSsrDistance = 30;
  Environment::ssr, ssrViewProjection, ssrCameraPosition, ssrCameraForward  // Lighting-Block: ssrViewProjection,
                                                                            // ssrInverseViewProjection, ssrCamera, ssrForward
  MeshRenderer::setScreenHistory(color, depth)   // Einheiten 11 und 12
  ```
  - Das Glas wird im undurchsichtigen Pass gezeichnet, bevor das Bild fertig ist, das es spiegeln soll. Deshalb
    läuft sein Strahl durch eine **Kopie des vorigen Bildes** (Farbe und Tiefe nach Szene, Gras, Wasser und
    Effekten, vor Regen und Nachbearbeitung) mit dessen Kamera (Abweichung vom Plan, der die Szene desselben Bildes
    annahm). Bewegtes hinkt ein Bild nach – in den welligen Scheiben nicht zu sehen. Die Kopie entsteht nur mit
    `high` in Welten mit Glas (Shader `water_copy`, RGBA16F + R32F in Bildgröße).
  - Der Strahl: 16 Schritte, höchstens 30 m, je Pixel versetzt; ein Treffer ersetzt Probe und Himmel nach seinem
    Gewicht (zum Bildrand und zum Strahlende hin weich), sonst bleibt die Probe. Die Strahlfunktion ist mit dem
    Wasser geteilt (`common/ssr.glsl`, `ssrTrace`; das Wasser zeichnet bytegleich wie vorher).
  - Grenze (wie im Plan): Senkrechte Scheiben spiegeln meist, was hinter der Kamera liegt – dort gilt die Probe;
    der Strahl trifft vor allem bei schrägem Blick die Häuser und Menschen daneben.
- **Abschluss (Menü, Passzeiten, Messung):** Menüeintrag „Fensterspiegelung“, Passzeiten `probes` (vor der Szene;
  die Würfelseiten nutzen die Schatten des vorigen Bildes) und `glass`. Gemessen in Leonberg mit welts Glas
  (`docs/perf/2026-11-25-fenster.md`): `medium` Pass `probes` 0,06 ms in Bildern mit einer Seite, sonst 0,001 ms;
  `high` +0,13–0,27 ms in der Szene und 0,05 ms Kopie; `low` im Rauschen. Alle Stufen im Budget.
- **Tests:** `tests/render/test_glass.cpp` (Stufen, Fresnel, Lighting-Block), `tests/asset/test_material.cpp`
  (Extras, Fehler → Vorgabe), `test_mesh_file.cpp` (Version 5, Version 4 ohne Glas, falsches Muster), GPU
  `test_glass.cpp` (frontal schwach, schräg stark, Muster zeichnen, `off` bytegleich, Mehrfach-Zeichnen gleich).
  F1b: CPU Anteil der Wachen über den Tag, Nachtfaktor, Lighting-Block; GPU nachts warm, wenn die Reihe wach ist,
  dunkel sonst und am Tag; im Raum nach seinem Licht dahinter, nicht nach einem Licht davor.
  F2: CPU `test_reflection_probes.cpp` (Platzierung: Abstände, Zusammenlegen, deterministisch; Seitenkameras = Tabellen
  des Shaders; Plätze nur im Umkreis, Budget je Bild, nur fertige Proben für den Shader, neu nach invalidate, Atlas
  ohne Überlappung); GPU `test_reflection_probes.cpp` (das Feld landet auf der Seite, die es sieht; Glas zeigt es
  richtig herum und auf der richtigen Seite, `low` liest keine Proben, eine Probe 80 m weg zählt nicht),
  `test_engine_probes.cpp` (Testszene: Raster mit Kästen, erst die nächsten, dann eine Seite je Bild; `low` und eine
  Welt ohne Glas: keine). F3: GPU `test_glass_ssr.cpp` (ein Feld auf dem Bild erscheint mit `high` im Glas darunter;
  findet der Strahl im vorigen Bild nichts, ist das Bild gleich `medium`). Abschluss: CPU Marker `VOB_PROBE_*`
  (stehen wie gesetzt, Wegpunkte halten Abstand), `test_engine_ui.cpp` (Menüeintrag mit vier Stufen).

### Gras (M17 Teile G1–G3, umgesetzt) – `Grass.hpp`, `grass.vert/.frag`, `runtime/EngineGrass.cpp`
- **Büschel auf der GPU:** Jedes Büschel ist ein Eintrag von 16 Byte (Fuß als drei Floats, gepackte Bits: Drehung,
  Höhe, Schicht, Farbton, Art, Gelände-Normale xz; `packGrassTuft`) in einem Speicherpuffer (std430, Bindung 6).
  Die Geometrie entsteht im Vertex-Shader aus `gl_VertexID`, ohne Vertex-Puffer und ohne Textur:
  - nah: 7 Halme je Büschel, je 5 Dreiecke (zwei Abschnitte und die Spitze), golden um den Fuß verteilt, nach außen
    geneigt;
  - fern: zwei gekreuzte Karten, aus denen `grass.frag` sechs Halme schneidet (Alpha-Test).
  - Je Stufe ein `drawInstanced` über alle sichtbaren Kacheln; der Shader findet die Kachel einer Instanz per
    binärer Suche in `uTileStart` (höchstens 96 Kacheln).
  - Blühende Büschel (5 %, Entscheidung 3): zwei Stängel mit weißem, gelbem oder blauem Kopf.
- **Kacheln:** 16 × 16 m (`GrassRing`). Kacheln, die näher als der Umkreis liegen, baut die CPU einmal, höchstens zwei
  je Bild, die nächsten zuerst; sie bleiben, bis sie `kGrassKeepMargin` (8 m) jenseits des Umkreises liegen. Jede
  Kachel hat einen festen Platz im Puffer. Gewürfelt wird aus den Kachelkoordinaten (gleiche Kachel, gleiche Liste):
  Kandidaten auf einem gejitterten Raster mit der Dichte der Stufe, jeder bleibt mit der Wahrscheinlichkeit
  seines Bodens.
- **Wo Gras wächst (`buildGrassTile`):** Dichte = geschärfter Anteil der Schicht am Boden (normiert wie im
  Gelände-Shader, `smoothstep(0,5; 0,8)`: auf dem Rand eines Pflasterwegs keins) × Dichte der Schicht × Maske.
  Kein Gras auf Löchern und an Hängen über 35°.
- **Gras je Schicht (Teil G2, `data/grass.toml`, `GrassTable`):** je Schichtname Dichte, Höhe [min, max], Farbe am
  Fuß und an der Spitze (linear), Blumen; `aliases` für weitere Namen derselben Schicht. Vertrag mit welt:
  `Wiese` (zweiter gültiger Name `grass` im Testlager) 1,0 mit 0,25–0,6 m und Blumen, `Waldboden` 0,25 (kurz),
  `Matsch` 0,1 (Feldwege bekommen etwas Gras), alle anderen keins. Fehlt die Datei oder ist sie falsch, gelten
  dieselben Werte eingebaut (Warnung mit Datei und Schlüssel). Die Engine liest sie bei jedem Weltladen.
- **Maske (Teil G2):** optional `terrain.grass_mask` (`world.md` „Grasmaske“), bilinear wie die Splat-Karten, Faktor
  0 … 1 auf die Dichte. welt liefert sie für Leonberg nach.
- **Überlagerung (Teil G3):** `<welt>.grass.png` neben der Weltdatei (`world.md` „Gras-Überlagerung“), im Editor
  gemalt: `grassMaskWithOverlay(Maske, R·A, A)` ersetzt die Maske dort, wo A zählt. Die Engine lädt sie mit dem ersten
  Kachelbau der Welt; `Engine::grassOverlay()` (legt sie leer an), `grassOverlayChanged(Rechteck)`,
  `saveGrassOverlay()`. Gemaltes macht nur die berührten Kacheln **veraltet** (`GrassRing::invalidate`): Sie zeigen ihr
  altes Gras, bis sie am selben Platz neu gebaut sind (höchstens `kGrassStaleRebuildsPerFrame` = 4 je Bild, die
  nächsten zuerst, zusätzlich zu den 2 neuen). Ein Undo macht alle Kacheln veraltet.
- **Fenster „Grass“ (Teil G3, Debug-Oberfläche):** Stufe (nur für diesen Lauf), Umkreis, Dichte, Kacheln/Plätze,
  ausstehend/veraltet, Büschel, gezeichnete Kacheln und Büschel nah/fern, Dreiecke, GPU-Zeit des Passes `grass`,
  Kachelbau im letzten Bild und das langsamste Bild seit dem Zurücksetzen, Maske/Überlagerung vorhanden, „rebuild“.
  Mit dem Overlay (F2) zeichnet die Engine die Kachelgrenzen auf dem Boden: grün mit Büscheln, grau leer, orange
  veraltet, dazu Kachel und Büschelzahl.
- **Gras weicht aus (Entscheidungen 4, 5):** Halme im Umkreis von 0,8 m um Figuren biegen weg (Spitze bis 0,6 × Halmhöhe
  seitlich, glatt abnehmend, Fuß fest; nur bis 2 m über oder unter den Füßen), für die 16 Figuren (Held, NPCs, Tiere)
  nächst der Kamera im Umkreis des Grases. Büschel im Umkreis von 0,5 m um liegende Items sind auf ein Drittel gekürzt
  (0,15 m weicher Rand), für die 32 nächsten Items. Beides in `grass.vert` (`uBenders`, `uShorteners`, auch im
  Schatten), die Engine sammelt die Punkte je Bild (`nearestGrassPoints`); CPU-Spiegel `grassBendTip`,
  `grassItemScale`. Tests: `test_grass.cpp` (CPU und GPU), `test_engine_grass.cpp` (ein Wolf biegt, Items kürzen).
- **Schatten der Vegetation (Teil V):** Kleine Deko (größenabhängig ausblendbar, größte Ausdehnung unter 1,5 m) wirft
  Sonnenschatten nur in den ersten zwei Kaskaden (`castsShadowInCascade` in `Visibility.hpp`). Instanz-Puffer je
  Modell und Zelle sind nach der Messung zurückgestellt (`docs/perf/2026-11-23-vegetation.md`: das Sammeln kostet
  0,04–0,09 ms).
- Im Editor pausiert die Simulation; damit der Kachelbau nicht auf die Kollision wartet, gleicht `updateGrass` sie
  dann selbst ab (bewegte Vobs, Undo).
- **Ausnahmen (Engine, `WorldGrassGround`):** auf dem Wegnetz (1,2 m breit), in Wasser, in Innenzonen und unter
  Häusern, Mauern, Felsen und Mobs. Für Büschel innerhalb der Bounds eines festen Objekts geht ein Strahl von 2 m
  über dem Boden bis 15 cm darunter; trifft er etwas anderes als das Gelände, entfällt das Büschel (so auch flach
  aufliegende Flächen). Der Ring beginnt neu, wenn die Physik neu gebaut wird (Modelle fertig geladen, Editor), die
  Splat-Gewichte gemalt werden oder die Stufe wechselt; solange die Physik aussteht, baut er nichts.
- **Ausblenden:** Auf dem letzten Viertel des Umkreises schrumpfen die Büschel zum Boden und dünnen per Dither aus.
  Nah/fern wird über 2 m um `bladeDistance` gedithert, jedes Büschel gehört genau einer Stufe.
- **Wind:** wie `WindKind::Grass` (linear vom Fuß, 25 % der Höhe, Böen aus `common/wind.glsl`); bei `render.wind =
  false` steht das Gras.
- **Licht:** Normale des Geländes (kein Streifenbild), Farbe vom dunklen Fuß zur hellen Spitze je Schicht, ±Farbton je
  Büschel; Sonnenschatten, Punktlichter (die nächsten 8 im Umkreis), Nebel wie das Gelände. Schatten wirft Gras nur
  in `high` (erste Kaskade, bis 15 m).
- **Durchgang:** nach dem deckenden Szenen-Pass, eigener GPU-Zeitabschnitt `grass`; Wasser und Effekte haben ihre
  Abschnitte `water` und `effects` jetzt immer (vorher ohne Wasser im `scene`).
- **Option** `[render] grass = auto  (Messung auf Intel UHD entfällt, Projektinhaber 2026-11-24)| off | low | medium | high` (Optionen → Grafik „Gras“); `auto` = `medium`, auf
  Intel `low`:

  | Stufe | Umkreis | Büschel/m² | 3D-Halme bis | Schatten |
  |---|---|---|---|---|
  | low | 20 m | 1,5 | 8 m | – |
  | medium | 35 m | 3 | 12 m | – |
  | high | 50 m | 5 | 20 m | bis 15 m |
- **Tests:** `tests/render/test_grass.cpp` (Stufen, gepackte Bits, Kachel deterministisch, Dichte nach Gewicht und
  Maske, Löcher, Hänge, Ausnahmen, Ring höchstens 2 Kacheln je Bild, ferne Kacheln fallen weg), GPU
  `test_grass.cpp` (Gras auf der Wiese, keins auf dem Pflaster daneben, aus zeichnet nichts, Wind bewegt die Halme),
  `test_engine_grass.cpp` (Testlager: Ring füllt sich mit 2 Kacheln je Bild, kein Büschel auf Wegen, im Wasser,
  unter Hütten und Felsen; Leonberg: keins in Räumen und Häusern). G3: `test_grass.cpp` (veraltete Kacheln am selben Platz,
  4 je Bild, die nächsten zuerst; Überlagerung über der Maske), `tests/editor/test_terrain_brush.cpp` (Pinsel
  „Gras“ und „grass reset“, kleine Schritte kommen an, Undo), `tests/world/test_terrain.cpp` (Pfad), GPU
  `test_editor.cpp` (Pinsel auf gesperrtem Gelände, Gras verschwindet, gespeichert neben der Kopie, Undo,
  neu geladen).

### Debug-Draw – `DebugDraw.hpp`, `debug_line.*`, `debug_text.*`, `common/debug.glsl`
```cpp
struct DebugStyle { Vec4 color{1}; f32 duration = 0; bool depthTest = true; };   // duration 0 = nur dieser Frame
class DebugDraw {                     // sammelt auf der CPU, Immediate-Mode
    void line(a, b, style); arrow(from, to, style); cross(p, size, style);
    void box(const AABB&, style); box(const Mat4& transform, Vec3 halfExtents, style);
    void circle(centre, normal, radius, style); sphere(centre, radius, style);
    void axes(const Mat4&, f32 size); frustum(const Mat4& viewProjection, style); grid(centre, size, spacing, style);
    void text(const Vec3& world, sv, style, f32 scale = 1);                   // zentriert, feste Pixelgröße
    void screenText(Vec2 pixels, sv, Vec4 color, f32 scale = 1, f32 duration = 0);
    void advance(f32 dt); void clear(); bool enabled = true;
};
void layoutDebugText(const DebugDraw::Text&, const Mat4& viewProjection, u32 w, u32 h, std::vector<DebugGlyphQuad>&);
class DebugDrawRenderer { static Result<DebugDrawRenderer> create(Device&, ShaderLibrary&);
    void render(Device&, const DebugDraw&, const Camera&, const rhi::Texture* sceneDepth, u32 w, u32 h); };
```
- Gezeichnet wird **nach dem Post-Pass direkt ins Fenster**: Farben sind Anzeigewerte (sRGB), ohne Tonemapping
  und Nebel. Linien 1 px (`GL_LINES`), Text als Glyphen-Quads; dynamische Vertex-Buffer wachsen bei Bedarf.
- **Verdeckung:** Der Shader vergleicht seine Tiefe mit der Tiefe des HDR-Ziels (`SceneTarget::depth()`), mit
  relativer Toleranz, damit Linien auf Flächen sichtbar bleiben. Verdeckte Linien erscheinen gestrichelt und blass,
  verdeckter Text blass; `depthTest = false` zeichnet immer voll.
- **Text:** eingebaute 8×8-Bitmap-Schrift (font8x8, Public Domain, `assets/LICENSES.md`), ASCII; andere Zeichen
  erscheinen als `?`, `
` beginnt eine neue Zeile. Weltpunkte hinter der Kamera erzeugen keinen Text; jede Glyphe
  bekommt einen dunklen 1-px-Schatten zur Lesbarkeit.
- **Lebensdauer:** `advance(dt)` einmal pro Frame nach dem Zeichnen (Echtzeit, auch bei Pause): Einträge ohne
  Dauer verschwinden nach einem Frame, andere nach Ablauf.
- **Engine:** `Engine::debugDraw()` für alle Module; das Overlay (Aktion `debug_draw`, F2, Start über
  `[render] debug_draw`) zeigt FPS/Frame-Zeit, Draw-Calls, Dreiecke, Kameraposition, Weltachsen und bei
  `--view-mesh` Bodenraster, Bounds mit Dateinamen und Fackel-Radien. Nur bei aktivem Overlay wird gezeichnet.

### Szene und Culling (Engine, M2)
- Die Engine hält eine Liste platzierter Modelle (`--view-mesh` oder `--scene`); gleiche glTF-Dateien werden nur
  einmal geladen. **Frustum-Culling** pro Objekt mit seinen Welt-Bounds: im Hauptpass gegen die Kamera, im
  Schattenpass gegen das Lichtvolumen jeder Kaskade (es reicht `casterExtension` zur Sonne, Werfer hinter der
  Kamera bleiben also erhalten). Die Bodenplatte wirft keinen Schatten.
- Ab M4 übernimmt `world` die Szene (`RenderScene`), dann mit Sichtweite und später Instancing.
- **Hintergrund:** oberhalb des Horizonts Verlauf zur Zenitfarbe, unterhalb bleibt er in der Horizont- = Nebelfarbe
  (dort läge nur unendlich ferner, voll vernebelter Boden), so gibt es hinter dem Weltrand keine Kante.

### Sichtbarkeit – `Visibility.hpp` (M4)
```cpp
struct CullSettings { f32 viewDistance; f32 sizeCull; };          // engine.toml [render], 0 = aus
CullResult cullByDistance(const AABB&, const Vec3& eye, const CullSettings&, bool sizeCullable);
class CullGrid { void build(span<const AABB>, f32 cellSize = 64); void query(const Frustum&, eye, maxDistance, out); };
```
- Die Engine sortiert alle Instanzen in ein **Raster** (64-m-Zellen über x/z; eine Zelle wächst auf die Bounds ihrer
  Objekte, große Objekte gehen nicht verloren). Haupt- und Schattenpass fragen erst Zellen ab (Frustum, Sichtweite),
  dann die Objekte darin. Neuaufbau, wenn sich Instanzen ändern.
- **Sichtweite** `view_distance` (Vorgabe 400 m; seit der Fernsicht deckt der Dunst dort nur ~21 %, große Objekte
  bleiben bis `far_view_distance`, unten): Abstand zum nächsten Punkt der Bounds.
  **Größe** `size_cull` (Vorgabe 0.005 ≈ 4 Pixel Radius bei 1600×900): nur Deko (`category` deco, world.md); Mobs und
  `gameplay` nie. Was der Hauptpass ausblendet, wirft auch keinen Schatten.
- Begründung der Vorgaben: Leonberg-Kern mit Fachwerk (905 Häuser, 1,6 Mio. Dreiecke) von START_UEBERSICHT –
  Bild ohne sichtbaren Unterschied (nur ferne Häuser im dichten Nebel), 4,16 → 2,91 ms (RTX 3080). Aufploppen an
  der Grenze verdeckt der Nebel; fällt es auf, ist es ein offener Punkt (kein Überblenden in M4).
- Overlay (F2): „hidden: N far, M small“.

### Fernsicht (Burg auf dem Engelberg, W9; 2026-11-28)
- **Große Objekte weit sichtbar:** `CullSettings::farDistance`/`farRadius` (`[render] far_view_distance` = 1500 m,
  `far_view_radius` = 4 m, 0 = aus). Objekte mit Begrenzungsradius ab 4 m (Häuser, Stadtmauer, Schloss, Kirche, die
  Burg; auch große Bäume) bleiben jenseits von `view_distance` (400 m) bis 1500 m sichtbar: `cullByDistance` liefert
  `KeptFar`, die Engine zeichnet sie in der **niedrigsten Detailstufe** (LOD 2; Modelle ohne Stufen ganz), ohne
  Schatten (der Schattenpass bleibt bei `view_distance`) und nicht drinnen (`indoor_view_distance`). Kleines endet
  wie bisher bei 400 m bzw. über `size_cull`.
- **Eigenes Raster:** nur die großen Instanzen in einem zweiten `CullGrid` (128-m-Zellen); der Hauptpass fragt das
  normale Raster bis `view_distance` und das Fern-Raster bis `far_view_distance` (nur was weiter als `view_distance`
  liegt) – keine Doppelten, wenig Mehrarbeit in der Stadt.
- **Dunst statt Nebelwand:** Vorgabe `fog_density` jetzt 0,0013 (90 % bei 1200 m, 97 % bei 1500 m; vorher 0,00562 =
  90 % bei 300 m), damit die Ferne weich im Dunst endet; Wetter (Regen, Nebel) verdichtet ihn wie bisher.
  `camera.far` 2500 m.
- **Gemessen** (RTX 3080 Laptop, Release, 1600×900; die GPU wechselte zwischen zwei Taktstufen, deshalb Paare aus
  derselben Stufe): Markt 10 Uhr 959 Zeichenaufrufe vorher wie nachher (1,35 → 1,37 Mio. Dreiecke), Bildzeit
  4,72 → 4,67 ms bzw. 8,16 → 8,56 ms; Engelberg-Gipfel (Perf-Szenario `engelberg`, `--cam=743,126,-119`) 846 → 1060
  Zeichenaufrufe, 0,43 → 0,63 Mio. Dreiecke, GPU 2,25 → 2,26 ms. Bilder `C:\GotharData\review\fernsicht\`.
- **Tests:** `test_visibility.cpp` (KeptFar, Grenzen, aus), GPU `test_engine_far_view.cpp` (großes Objekt bei 900 m
  gezeichnet, kleines und eines bei 2 km nicht, 0 = aus).

### Himmel – `background.frag`, `render::Sky` (M4)
- Verlauf vom Horizont (= Nebelfarbe, damit Fernes in den Himmel übergeht) zum Zenit, Sonnenscheibe mit Schein,
  Mondscheibe, prozedurale Sterne (feste Zellen der Blickrichtung, zum Zenit hin eingeblendet). Unter dem Horizont
  bleibt die Nebelfarbe. Werte je Uhrzeit aus `world::DayCycle` (world.md „Spielzeit & Umgebung“); die Engine setzt
  `Environment` und `Sky` jeden Frame aus der Spielzeit.

### Multi-Draw – `MeshRenderer::drawBatched` (M4, B2)
```cpp
struct MeshDrawItem { const Mesh* mesh; const MaterialSet* materials; Mat4 model; AABB bounds; };
void drawBatched(Device&, span<const MeshDrawItem>, const Camera&);     // Hauptpass
void drawShadowBatched(Device&, span<const MeshDrawItem>, const Cascade&); // je Kaskade
void beginFrame();  BatchStats lastBatch();  shared_ptr<const MaterialDefaults> defaults();
```
- Deckende und Alpha-Test-Submeshes von Arena-Meshes werden nach (Pipeline, Material-**Werten**, Geometrie-Block)
  gruppiert, je Gruppe **ein** `glMultiDrawElementsIndirect`. Modellmatrix, Normalenmatrix und Punktlichter je Draw
  liegen in einem SSBO (`common/draws.glsl`); jeder Draw trägt seinen Index als `baseInstance`, ein Instanz-Attribut
  (Divisor 1) liefert ihn dem Shader – **kein `gl_DrawID`/`ARB_shader_draw_parameters` nötig** (GL 4.3-Kern, auch
  Mesa llvmpipe in der CI). Durchsichtige Submeshes und Meshes außerhalb einer Arena: einzeln, danach.
- **Instanzen (Phase 3, E3):** Die Draws eines Passes werden nach Modell und LOD geordnet, so liegen die Datensätze
  gleicher Modelle hintereinander; dasselbe Submesh aufeinanderfolgender Datensätze wird **ein** Befehl mit
  `instanceCount` > 1 (das Instanz-Attribut zählt ab `baseInstance` weiter). `BatchStats::commands` zählt die
  Befehle. Leonberg: 3448 Submeshes → 2113 Befehle (Markt), die Häuser sind meist Einzelstücke.
- **Figuren (Phase 3, E3):** Animierte Figuren (Menschen, Tiere) kommen nur in einen Pass, wenn ihre Box (3 × 3 m
  breit, 3 m hoch) im Sichtkegel bzw. im Lichtvolumen der Kaskade liegt und nah genug ist: `[render] figure_distance`
  150 m, Schatten `figure_shadow_distance` 40 m (`render::FigureCull`, `figureInView`). Vorher kam jede Figur der Welt
  in jeden Pass: in Leonberg etwa 1440 von 1900 Draw-Calls je Bild (vier Kaskaden und Hauptpass je ~360).
- **Innenräume (Phase 3, E2):** Steht die Kamera in einer Innenzone (`indoorAmount` > 0,5, world.md „Zonen“), zeichnet
  das Bild nur, was näher als `[render] indoor_view_distance` (30 m) liegt – Modelle, Gelände-Kacheln und Figuren;
  durch Fenster und Tür sieht man die Nähe. Schatten werfen dann nur diese Dinge (bis 30 m); die Sonnenschatten
  (durch die Fenster) enden bei `indoor_shadow_distance` (12 m), Kaskaden, die weiter beginnen, entfallen in diesem
  Bild. Jenseits davon bekommen Räume keine Sonne (`1 − indoorAmount`), draußen volle Sonne (Fix 2026-11-24: vorher
  wurde mit nie gezeichneten Kaskaden schattiert – Schattenweite 0, Sonne im fensterlosen Weinkeller;
  GPU-Test `test_engine_indoor_sun.cpp`). Ein echtes Portal (nur durch Öffnungen)
  bleibt offen. Leonberg: Stube der Krummen Gans 2,6 Mio. → 0,26 Mio. Dreiecke, 1917 → 184 Draws (mit E3).
- **Einrichtung von außen (M17, 2026-11-24):** Was ganz in Innenzonen liegt (alle acht Ecken der Bounds in Boxen,
  5 cm Toleranz; `render::roomsHolding`, je Objekt beim ersten Bild nach dem Laden bzw. nach Zonen-/Szenen-Änderung),
  fehlt im Hauptbild und in den Schattenkaskaden, solange die Kamera in **keiner** Innenzone steht und weiter als
  `[render] indoor_cull_distance` (12 m, 0 = aus) von jeder seiner Boxen entfernt ist. Von nahem sieht man durch
  Fenster und Tür hinein; drinnen gilt die Regel oben. `Engine::culledIndoors()`/`culledIndoorShadows()` zählen.
- Gleiche Werte in verschiedenen Modellen bündeln, weil alle `MaterialSet`s die neutralen Texturen des Renderers teilen
  (`MaterialSet::create(…, defaults())`), und Texturen aus Dateien über den Textur-Cache dieselben Objekte sind:
  Modelle auf demselben Trim-Sheet bündeln miteinander.
- Pufferung: drei Puffersätze im Wechsel je Frame, innerhalb eines Frames hängt jeder Pass hinten an (kein
  Überschreiben, solange die GPU liest); Wachstum in Zweierpotenzen.
- **`[render] multi_draw`**: `"auto"` (Vorgabe) = an, außer auf Intel-GPUs; `"on"`/`"off"` erzwingen.
- Messung Leonberg-Kern mit Fachwerk (905 Häuser, 1,6 Mio. Dreiecke, Release, 1600×900):

  | GPU | einzeln | Multi-Draw |
  |---|---|---|
  | RTX 3080 Laptop, Übersicht | 3,06 ms, 5477 Draws | **2,17 ms**, 477 Draws (Hauptpass: 15 Bündel für 1649 Submeshes; Rest = 336 Gelände-Kacheln) |
  | RTX 3080 Laptop, Marktplatz | 3,06 ms | **2,05 ms** |
  | Intel UHD, Übersicht | **22,2 ms** (45 FPS) | 25,0 ms |

  **Offener Punkt (Intel):** Dort begrenzt die GPU, nicht die CPU; Multi-Draw kostet ~10 %. Geprüft und nicht die
  Ursache: Puffer-Stalls (Rotation ohne Wirkung), Normalenmatrix je Vertex (vorberechnet ohne Wirkung). Vermutung:
  indirekte Draws und SSBO-Zugriff je Vertex auf Intel teurer; Gelände-Kacheln (336 Draws) sind der nächste Hebel.
- Z-Fighting: Wo Geometrie deckungsgleich überlappt (modulare Wände der Testszene), gewinnt bei gleicher Tiefe der
  zuletzt gezeichnete Teil – Multi-Draw zeichnet in anderer Reihenfolge, das Bild unterscheidet sich dort in einzelnen
  Pixeln. Inhalte sollen keine doppelten Flächen haben (Budget-Tabelle).

### Geometrie-Arena – `GeometryArena.hpp` (M4)
```cpp
class GeometryArena { Result<GeometrySlice> allocate(Device&, span<const asset::Vertex>, span<const u32>);
                      void bind(Device&, u32 block) const; usize blockCount(), usedVertices(), usedIndices(); };
static Result<Mesh> Mesh::create(Device&, GeometryArena&, const asset::MeshData&);   // Mesh in der Arena
```
- Statische Meshes der Engine liegen in gemeinsamen Blöcken (je 1 Mi Vertices / 4 Mi Indices, größere Meshes in
  eigenem Block), First-Fit mit Freiliste; freigegebene Bereiche werden zusammengelegt und wiederverwendet (Hot-Reload).
  `GeometrySlice` gibt seinen Bereich im Destruktor zurück; die Arena muss alle Meshes überleben.
- Gezeichnet wird mit `firstIndex`/`baseVertex`; das Device merkt sich je Vertex-Array (uid) die angehängten Puffer
  und hängt gleiche nicht erneut an (`FrameStats::bufferBinds`). Grundlage für Instancing (Teil B).
- Messung (RTX 3080, 5400 Modelle mit je eigener `.glb`): Die frühere Überlinearität lag **nicht** an den Puffern
  (Hypothese widerlegt: mit Arena 0 Bindungen, Zeit unverändert), sondern an `AssetManager::pruneCache` (O(n²) je
  Frame); behoben, 83 → ~10 ms.

### Gelände – `Terrain.hpp`, `terrain.vert/.frag` (M4)
```cpp
struct HeightfieldDesc { u32 width, height; f32 cellSize; Vec2 firstSample; f32 minY, maxY; std::span<const u16> samples; };
struct TerrainSurfaceDesc { std::vector<const asset::TextureData*> splatMaps; std::vector<Layer{albedo, tile}> layers;
                             std::span<const u8> holes; };   // max. 8 Schichten, Löcher je Zelle
class TerrainRenderer { static Result<TerrainRenderer> create(Device&, ShaderLibrary&, const HeightfieldDesc&, const ShadowSettings&);
    Result<void> setSurface(Device&, const TerrainSurfaceDesc&); u32 layerCount(); bool hasHoles();
    void drawShadow(Device&, const Cascade&); void draw(Device&, const Camera&, const LightList*);
    static u32 lodFor(f32 distance, f32 lodDistance); f32 lodDistance = 96; u32 drawnChunks(); };
// MeshRenderer::bindLighting(Device&): Licht-Block + Schatten-Atlas für andere Renderer
```
- `render` kennt nur `HeightfieldDesc` (keine `world`-Typen); `world::Heightfield` liefert ihn. Höhen liegen als
  **R16**-Textur (neues RHI-Format) vor und werden im Vertex-Shader per `texelFetch` gelesen; Normalen aus
  Nachbar-Samples.
- **Kacheln** zu 64×64 Zellen aus vier gemeinsamen Gittern (1/2/4/8 Samples Schrittweite); die Stufe wählt die
  Entfernung zur Kachel (`lodFor`: volle Auflösung bis `lodDistance`, dann eine Stufe je Verdopplung). **Schürzen**
  am Kachelrand verdecken Risse zwischen Stufen. Frustum-Culling je Kachel, Punktlichter je Kachel.
- Schatten: Gelände wirft und empfängt; im Schattenpass mit der gröbsten Stufe. Licht und Nebel wie Meshes;
  ohne Splat-Schichten Einfärbung nach Hangneigung und Höhe.
- **Splat** (Teil B): bis zu 8 Schichten. Gewichte aus 1–2 RGBA-Karten (2D-Array, linear, Pixel-Mitten auf Samples),
  Albedos als 2D-Array (sRGB, Kachelung `tile` über Welt-xz, anisotrop). Im Shader werden alle Schichten gelesen
  (gleichförmiger Kontrollfluss) und nach normierten Gewichten gemischt. `setSurface` prüft Anzahl, Größen und
  Formate und meldet Fehler mit Text; die bisherige Oberfläche bleibt dann.
- **Löcher**: R8-Textur je Zelle, `discard` im Haupt- und Schattenpass (der Schattenpass nutzt `terrain.frag` mit
  `SHADOW`). Texture-Units: 4 Höhen, 5 Splat, 6 Schichten, 7 Löcher; ohne Splat/Löcher 1×1-Platzhalter.
- RHI: `TextureDesc::layers`/`array` für 2D-Array-Texturen, `Texture::upload(level, data, layer)`;
  `createTextureArray(device, layers, TextureArrayUsage::Colour|Data)` (TextureUpload.hpp) prüft gleiche Größe,
  Format und Mip-Zahl mit klarer Meldung; `ShaderProgram::setUniform(name, span<const f32>)`.

### Engine-Anbindung
Mit Fenster und `EngineConfig::render` (Standard an) erzeugt die Engine `GlContext` → `Device` →
`ShaderLibrary`, setzt VSync aus `[window] vsync` und zeichnet pro Frame einen **Abendverlauf nach
Blickrichtung** als Hintergrund (Vollbild-Dreieck aus `gl_VertexID`, inverse View-Projection als Uniform;
Platzhalter für den Himmel in M4), dann Puffertausch. `--no-render` startet ein Fenster ohne OpenGL.
**Modell ansehen:** `--view-mesh=<pfad.gltf>` lädt ein glTF samt Materialien (`MaterialSet` + `MeshRenderer`),
zeigt es am Ursprung und richtet die Debug-Kamera so aus, dass das Modell im Bild ist (Fluggeschwindigkeit nach
Modellgröße).
Das Modell steht auf einer Bodenplatte (`asset::makePlane`, `--no-ground` lässt sie weg), die seine Schatten zeigt.
Beleuchtung dabei: tiefe warme Abendsonne, kühles Ambient und eine warme Test-„Fackel“ über dem Modell;
`--no-sun` schaltet die Sonne ab, um das Punktlicht allein zu beurteilen.
**Debug-Kamera:** `engine.camera()`, gesteuert über die Aktionen (Lauf-/Dreh-Aktionen, `jump`/`sneak` hoch/runter,
`run` schnell) und gehaltene rechte Maustaste (relativer Mausmodus); läuft in Echtzeit, auch bei Pause.
Werte aus `[camera]` (`fov`, `near`, `far`, `mouse_sensitivity`, `fly_speed`). Tests mit echter GPU: Suite
`render_gpu` (CTest-Label `gpu`).

## Schichten
1. **RHI** (`render/rhi/`, siehe oben): `Buffer`, `Texture`, `Sampler`, `ShaderProgram`, `Pipeline`,
   `Framebuffer` (umgesetzt); `CommandList` erst mit Multithreading (M17). RAII-Wrapper um GL-Objekte, DSA-Stil.
2. **Renderer**: `Mesh`, `Material`, `Camera`, `Light`, `RenderScene` (Liste sichtbarer Objekte, von `world` befüllt), Passes.
3. **Features**: Himmel, Schatten, Nebel, Partikel (M12), Wasser/Post (M17), Debug-Draw, ImGui-Backend.

## Frame-Ablauf (Ziel)
```
cull (frustum + distance) → shadow pass (CSM, 3–4 Kaskaden) → depth prepass
→ opaque (forward+, clustered point lights) → alpha-tested (vegetation) → sky
→ transparent (particles, water) → post (fog, tonemap, bloom) → UI
```

## Stil-Ziel
Gothic lebt von Stimmung, nicht Realismus: starker **Distanznebel** passend zur Himmelsfarbe,
warme Punktlichter (Fackeln, Feuer) mit Flackern, dunkle Nächte, farbige Tageszeiten.
Wichtig ist ein **zeitabhängiges Farbschema** (Himmel, Nebel, Ambient, Sonne) als Daten-Kurve.

## Leistungsbudgets (verbindlich für Inhalte)
Mit den Inhalts-Spuren abgestimmt; Messungen auf RTX 3080 Laptop (Release, 1600×900, Schatten an), Ziel bleibt
spielbar auf Intel UHD. Änderungen nur nach Absprache (`docs/coordination.md`).

| Bereich | Budget | Spur / Vertrag |
|---|---|---|
| Figuren-Texturen gesamt | **≤ 512 MB VRAM** (BC7/BC5, mit Mips); je NPC ≈ 4–6 MB ohne geteilte Haut | figuren, `characters-pipeline.md` §2.3 |
| Figuren-Texturgrößen | Haut ≤ 2048², Kleidung und Haare ≤ 1024², Augen/Brauen/Wimpern ≤ 256², Normal-Map ≤ Basisfarbe, Zweierpotenzen; geteilte Texturen als externe Dateien (sonst kein Teilen) | figuren |
| Figuren-Geometrie | lod0 ≤ **20 000** Dreiecke je Figur (Körper+Kleidung 8–15 k, Kopf 3–5 k), lod1 ≈ 50 %, lod2 ≈ 20 % | figuren, §2.2 (LOD-Vertrag) |
| Fachwerk-Häuser (W5) | ≤ **2 000** Dreiecke je Haus, Kern ≤ 2 Mio.; 5 Materialien mit gleichen Werten in allen Häusern; Balken als einfache Quader, keine doppelten Flächen | welt |
| Gelände | Heightmap bis 2000×2000 Samples (Leonberg: 667 FPS), bis 8 Splat-Schichten | welt, `world.md` „Gelände“ |
| Vobs je Welt | 5400 Einzel-Vobs mit je eigenem Modell ≈ 10 ms je Frame (nach #65); mehr erst mit Teil B (Multi-Draw, Distanz-Culling) | welt |

## Geplante API (Ausschnitt)
```cpp
namespace g7::render {
class Renderer {
public:
    Result<void> init(platform::Window&, const RenderConfig&);
    void beginFrame(const Camera&, const Environment&);   // Environment: sun dir/color, ambient, fog, sky colors
    void submit(const MeshDrawItem&);                     // mesh, material, world matrix, skinning palette (opt.)
    void submitLight(const PointLight&);
    void endFrame();                                      // executes passes, presents
    DebugDraw& debug();
};
}
```

## Plan M17: Wasser und Post-Processing (freigegeben 2026-11-07)
Auftrag des Projektinhabers (über den Koordinator): **Wasser** mit Reflexion und leichter Brechung für die Glems und
den Teich, dazu ein Unterwasser-Effekt; **Post-Processing** mit Bloom, Farbkorrektur je Tageszeit und Zone und
optional SSAO. Roadmap M17, Punkte „Wasser-Rendering“ und „Post-Processing“.

### Ausgangslage
- **Wasser** ist heute eine halbtransparente Fläche je `water`-Box (`asset::makePlane`, Blend, beidseitig;
  `Engine::instantiateScene`). Leonberg hat **186 Boxen** für die Glems (Stufen an den Überlappungen, `kind` leer),
  das Testlager den Teich. Schwimmen und Tauchen gibt es seit M5 (`world::WaterBodies::surfaceAt`, Luftvorrat).
- **Post** ist ein Pass: `SceneTarget` (RGBA16F + Depth32F) → `post.frag` (Belichtung, Tonemapping ACES, sRGB,
  Dithering). Es gibt keinen Tiefen-Vorpass und keine Normalen außer im Forward-Shader.
- **Stimmung** kommt aus `data/environment.toml` (Schlüsselbilder je Uhrzeit: Sonne, Mond, Ambient, Nebel, Himmel);
  `[zone]` ist dort für M17 reserviert. Zonen gibt es als `indoor`, `music`, `ambient` (`world.md` „Zonen“).
- Es gibt **keine GPU-Zeitmessung** je Pass.

### Grundsätze
- Alles in `render` (Shader unter `engine/render/shaders/`), die Engine füllt Parameter je Frame. Keine neue
  Bibliothek, **keine ADR nötig**: Die Verfahren (Screen-Space-Reflexion, Bloom-Kette, parametrische Farbkorrektur,
  SSAO) sind Standard und hinter der RHI rückbaubar. Erst echtes Raytracing für Fenster bräuchte das
  Vulkan-Backend und dafür eine ADR (Offene Fragen unten).
- **Werte als Daten:** Farbkorrektur, Bloom und Wasserfarben in `data/environment.toml` (Tageszeit, Zonen) und
  `data/water.toml` (Wasserarten), mit Hot-Reload wie die Umgebung.
- **Abschaltbar:** Jeder Effekt hat einen Schalter unter `[render]` und im Reiter **Grafik** der Optionen; aus heißt
  der heutige Look, ohne Mehrkosten (ein Shader-Zweig bzw. ausgelassener Pass).
- **Budget gemessen:** Teil 1 bringt GPU-Zeitmessung je Pass; jeder Teil zeigt seine Zeit im Fenster „Gothar“ und im
  Benchmark (`--benchmark` schreibt die Passzeiten).

### Teile (je ein PR, in dieser Reihenfolge)
1. **P1 – Zeitmessung und Bloom**
   - RHI: `rhi::TimerQuery` (`GL_TIME_ELAPSED`, doppelt gepuffert, Ergebnis ein Frame später) und
     `render::PassTimes` (Name → ms, gleitender Mittelwert). Fenster „Gothar“ und Benchmark zeigen sie.
   - Bloom auf dem HDR-Bild vor dem Tonemapping: Helligkeits-Schwelle mit weichem Knie, Abwärtskette aus
     5 Mip-Stufen (13-Tap-Filter), Aufwärtskette mit Zelt-Filter (wie „Call of Duty: Advanced Warfare“),
     Mischung in `post.frag`. Neue Dateien `Bloom.hpp/.cpp`, `bloom_down.frag`, `bloom_up.frag`.
   - Werte: `bloom_threshold`, `bloom_knee`, `bloom_intensity` je Tageszeit-Schlüssel in `environment.toml`
     (nachts mehr Glühen um Fackeln, mittags kaum). `[render] bloom = true`.
   - Tests: CPU – Schwelle/Knie-Kurve, Mischgewichte; GPU – ein heller Punkt strahlt in die Nachbarn, unter der
     Schwelle bleibt das Bild gleich, `bloom = false` ergibt die Bytes von vorher; Zeitmessung liefert Werte > 0.
2. **P2 – Farbkorrektur je Tageszeit und Zone**
   - Parametrisch im Post-Shader, **ohne LUT-Dateien**: Weißabgleich (Temperatur, Tönung), Belichtung,
     Kontrast, Sättigung, Lift/Gamma/Gain, Vignette. Grund: in den Daten lesbar und von Hand einstellbar, keine
     Bild-Assets; eine 3D-LUT kann später als Option dazukommen.
   - Werte je Tageszeit-Schlüssel (`grading_*` in `[[key]]`) und je Zone (`[zone.<wert>]` mit Überschreibungen,
     z. B. `[zone.LEO_KIRCHE]`, `[zone.innen]` als Vorgabe für alle `indoor`-Zonen). Übergang beim Betreten einer
     Zone weich über 1,5 s. Neu: `render::Grading` (Struct, Mischung, Uniforms), `world/DayCycle` liefert ihn.
   - Tests: CPU – Mischung zweier Gradings, Interpolation über den Tag, Zonenvorrang (innen vor Musikzone),
     neutrale Werte = Identität; GPU – neutrales Grading ändert keinen Pixel, Sättigung 0 ergibt Grau.
3. **W1 – Wasseroberfläche mit Brechung und Tiefe**
   - Eigener Pass nach dem Opaken und dem Himmel, vor Partikeln: Kopie von Farbe und Tiefe des `SceneTarget`
     (eine Blit-Kopie je Frame, nur wenn Wasser sichtbar ist), dann je Wasserfläche `water.vert/.frag`.
   - Normalen aus zwei verschobenen, gekachelten Rausch-Normalkarten, **im Code erzeugt** (kein Bild-Asset).
     Bei Flüssen fließt das Muster entlang einer Richtung (siehe Vertrag unten), bei Teichen nur Wellen.
   - **Brechung (leicht):** die Kopie des Bildes, um die Normale versetzt (höchstens 2 % der Bildbreite), nur dort,
     wo der Versatz unter Wasser liegt (Tiefenvergleich, sonst kein Versatz).
   - **Wassertiefe:** Farbe und Sicht nach der Tiefe (Beer-Lambert mit Absorption je Farbkanal), Uferkante weich
     über die Tiefendifferenz, kein harter Schnitt am Ufer.
   - Fresnel (Schlick) mischt zwischen Brechung und Reflexion; die Reflexion ist in W1 noch der Himmel
     (Horizont- und Zenitfarbe aus der Tageszeit) plus Sonnenglanz (Blinn-Phong).
   - Daten `data/water.toml`: je Wasserart (`river`, `pond`, Vorgabe) Absorption, Streufarbe, Wellengröße und
     -tempo, Glanz. `[render] water_quality = "low"|"medium"|"high"` (low = heutige Fläche plus Fresnel und Glanz,
     ohne Kopien).
   - Tests: CPU – Fresnel, Absorption; GPU – tieferes Wasser ist dunkler, ein Objekt unter Wasser erscheint
     versetzt und getönt, über Wasser liegt nichts versetzt, die Uferkante hat keinen Sprung.
4. **W2 – Reflexion**
   - **Screen-Space-Reflexion** nur auf Wasserpixeln: Strahl im Tiefenpuffer (halbe Auflösung, höchstens 32
     Schritte, Binärsuche am Ende), weicher Rand am Bildrand, Rückfall auf den Himmel aus W1 wo der Strahl nichts
     trifft.
   - Grund gegen planare Spiegel: Die Glems besteht aus 186 Boxen auf vielen Höhen; ein zweites Rendern der Szene
     je Höhe ist zu teuer. Planare Spiegelung bleibt als spätere Stufe für einzelne ebene Flächen (Teich) möglich.
   - Nur bei `water_quality = "high"`. Tests: GPU – ein heller Würfel über dem Wasser erscheint gespiegelt an der
     richtigen Stelle, außerhalb des Bildes Rückfall auf den Himmel.
5. **W3 – Unterwasser**
   - Kamera unter der Oberfläche (`WaterBodies::surfaceAt` am Kamerapunkt, wie das Tauchen): im Post-Pass
     Tönung und dichter Nebel in der Wasserfarbe (Sichtweite je Wasserart), leichte Wellenverzerrung,
     Lichtflecken (Kaustik) optional; die Oberfläche von unten mit Totalreflexion am Rand (Snell-Fenster vereinfacht).
   - Ton: Musik und Umgebung gedämpft (der vorhandene Tiefpass, `audio::setMuffle`), solange die Kamera unten ist.
   - Tests: CPU – Kamera knapp über/unter der Oberfläche; GPU – unter Wasser ist das Bild getönt und die Ferne im
     Nebel, über Wasser nicht.
6. **P3 – SSAO (optional)**
   - Braucht einen **Tiefen-Vorpass** (Opakes nur Tiefe, danach Shading mit `GL_EQUAL`), der auch Überzeichnung
     spart. SSAO halbe Auflösung aus Tiefe (Normalen aus der Tiefe rekonstruiert), 8–12 Proben, bilaterale
     Unschärfe; das Ergebnis dämpft **nur das Umgebungslicht** im Forward-Shader (Sonne und Punktlichter bleiben).
   - `[render] ssao = false` als Vorgabe (Vorschlag), an in der Stufe „hoch“.
   - Tests: GPU – eine Innenecke wird dunkler als eine freie Fläche, `ssao = false` ändert nichts; Vorpass
     ergibt dasselbe Bild wie ohne.

### Budget je Effekt (1600×900, RTX 3080 Laptop, Release; Intel UHD in Klammern als Zielwert der Stufe „niedrig“)
| Effekt | Budget | Stufe niedrig |
|---|---|---|
| Bloom (5 Stufen) | ≤ 0,4 ms | ≤ 1,5 ms (3 Stufen) |
| Farbkorrektur | ≤ 0,1 ms (im Post-Pass) | ≤ 0,3 ms |
| Wasser W1 (Kopien + Fläche) | ≤ 0,6 ms bei sichtbarem Fluss | ohne Kopien: ≤ 0,3 ms |
| Reflexion W2 (SSR, halbe Auflösung) | ≤ 0,8 ms | aus |
| Unterwasser W3 | ≤ 0,2 ms | ≤ 0,5 ms |
| SSAO P3 (halbe Auflösung) | ≤ 1,2 ms; der Vorpass spart Überzeichnung (netto gemessen) | aus |
| **Summe hoch** | **≤ 3,3 ms** | |

Überschreitet ein Effekt sein Budget in der Messung, wird er heruntergestuft (weniger Schritte, kleinere Auflösung),
nicht das Budget angehoben (wie bei den Testgruppen).

### Grafik-Optionen (Reiter „Grafik“, gespeichert wie bisher nur bei Abweichung)
| Option | Schlüssel | Werte | Vorgabe |
|---|---|---|---|
| Wasserqualität | `render.water_quality` | niedrig / mittel / hoch | mittel |
| Bloom | `render.bloom` | an / aus | an |
| Farbkorrektur | `render.grading` | an / aus | an |
| Umgebungsverdeckung (SSAO) | `render.ssao` | an / aus | aus |
| Unterwasser-Verzerrung | `render.underwater_distortion` | an / aus | an |

### Vertrag mit welt (vereinbart 2026-11-07, welt setzt die Daten)
- `water.kind` wird belegt: `river` (fließt) und `pond` (steht), leer = `pond`. Fließrichtung bei `river`:
  **lokale +X-Achse der Box** (die Box ist nur um Y gedreht), Tempo aus `data/water.toml`. Das ersetzt das in
  `world.md` vorgemerkte Gefälle-Feld für die Darstellung; ein echtes Gefälle-Feld bleibt möglich. Betroffen:
  welt (Glems-Boxen bekommen `kind = "river"` und eine Drehung entlang des Flusslaufs), Vertragszeile in
  `docs/coordination.md` erst nach Zustimmung.

### Entscheidungen zum Spielgefühl (Projektinhaber, 2026-11-07: alle acht wie vorgeschlagen; rückbaubar in den Daten)
1. **Bloom-Stärke:** dezent – nur Feuer, Fackeln, Zauber und die Sonne glühen; Schwelle bei Luminanz 1,0,
   Stärke 0,12 tags, 0,2 nachts. (Gothic hatte keinen Bloom; ein starker Bloom wirkt schnell „modern“.)
2. **Farbstimmung je Tageszeit:** Morgen kühl-golden (leicht entsättigt), Mittag neutral, Abend warm-orange mit
   mehr Kontrast, Nacht blau und entsättigt (Sättigung 0,7), Gewitter (später) grau-grün.
3. **Zonen:** Innenräume warm (Kerzen-/Herdlicht, +Kontrast), Kirche kühl und heller, Wald (Testlager) leicht
   grün, Leonberger Gassen neutral; Übergang 1,5 s.
4. **Vignette:** leicht (Stärke 0,15) immer an, dunkler in Innenräumen.
5. **Wasserfarbe:** Glems trüb grün-braun (Sicht unter Wasser ca. 4 m), Teich dunkel-oliv (ca. 3 m).
6. **Reflexion:** leicht gewellte Spiegelung, bei ruhigem Teich klarer als im Fluss; Sonnenglanz deutlich.
7. **Unterwasser:** grün-blaue Tönung, dichte Sicht, leichte Wellenverzerrung, Ton gedämpft; Kaustik zunächst aus.
8. **SSAO:** standardmäßig aus (kostet, Gothic-Look kommt ohne aus); an nur in der Stufe „hoch“.

### Technische Entscheidungen (Koordinator, 2026-11-07)
- **Reihenfolge** P1 → P2 → W1 → W2 → W3 → P3 (Zeitmessung zuerst, weil alle Budgets davon abhängen).
- **SSR ohne ADR:** Screen-Space-Reflexion braucht weder eine neue Bibliothek noch ein neues Backend; sie ist ein
  Shader-Verfahren hinter der vorhandenen RHI und lässt sich abschalten bzw. ersetzen. Bezug zu den **spiegelnden
  Fenstern** (Offene Fragen unten): Dieselbe SSR-Stufe kann später Glas-Materialien spiegeln (mit Reflexions-Proben
  je Zone als Rückfall); erst echtes Raytracing bräuchte das Vulkan-Backend und dann eine ADR.
- **Tiefen-Vorpass** erst mit P3, außer W1 misst einen klaren Gewinn.
- **`water.kind`:** vereinbart mit welt (2026-11-07, `docs/coordination.md`): `river` (Glems) oder `pond`
  (Parksee); bei `river` zeigt lokal +X stromabwärts. welt setzt die Daten in einem eigenen PR; bis dahin gilt
  fehlendes `kind` als Vorgabe (stehend).

## Plan M17: Zauber-Effekte – Glühen und Verzerrung (freigegeben 2026-11-08)
Teile G und V des Plans „Magie-Nachträge“ (`gameplay.md`, dort auch Teil T Telekinese und die Gefühlsfragen
9–13, alle nach Vorschlag entschieden). Werte als Daten in `data/fx/*.toml` bzw. `data/spell_fx.toml`.

### Teil G – Glühen beim Wirken und Treffen
- **Was:** ein additiver Rand- und Flächenschein auf Figuren (skinned) in einer Farbe, zeitlich gesteuert:
  - Wirken: Hand und Unterarm (Gewicht aus den Knochen `hand_r`/`lowerarm_r` des Referenz-Skeletts,
    `animation.md`), Rand der Gestalt schwach; Stärke steigt je Aufladestufe.
  - Treffen: kurzes Aufblitzen in der Farbe der Schadensart, Brennen glimmt pulsierend, Schlaf schimmert.
- **Wie:** `MeshRenderer::drawSkinned` bekommt je Figur einen `FigureGlow { Vec3 color; f32 rim, hand; }`
  (Uniform `uGlow`, nur Varianten `SKINNED`). `mesh.frag` addiert `color · (rim · fresnel⁴ + hand · Knochengewicht)`
  zum Emissive; der Bloom (P1) macht den Schein. Das Knochengewicht kommt aus den Skin-Gewichten im Vertex-Shader
  (Summe der Gewichte auf die Hand-Knochen), also kein neues Attribut.
- **Daten:** `data/spell_fx.toml`:
  - `[glow.<spell>] color, hand, rim, per_stage`;
  - `[hit.<damage>] color, strength, seconds` (fire, magic);
  - `[state.burning]`, `[state.asleep]`.
  Spells ohne Eintrag leuchten nicht.
- **Engine:** `EngineMagic.cpp` setzt den Wert des Zaubernden je Frame aus Aufladestufe und Zauber;
  Treffer und Zustände klingen nach `seconds` ab (`FigureGlowState`, rein, testbar).
- **Budget:** praktisch 0 (ein paar Rechnungen im Fragment-Shader der Figuren); ≤ 0,05 ms.
- **Tests:**
  - CPU `tests/render/test_spell_fx.cpp`: Laden der Daten, Abklingen, Stufen;
  - GPU `test_skinned_render.cpp`: Glühen hellt nur die Hand bzw. den Rand auf, ohne Glühen bytegleich;
  - Runtime: beim Aufladen hat der Held Glühen, ein Feuertreffer blitzt 0,3 s.
  - Prüfbilder: Feuerpfeil aufladen bei Nacht im Testlager, Getroffener im Aufblitzen, Brennender.

### Teil G – umgesetzt (`SpellFx.hpp`, `runtime/EngineSpellFx.cpp`, `data/spell_fx.toml`)
```cpp
struct GlowLook { Vec3 color; f32 hand, rim, fill, perStage, seconds, pulse; };
struct SpellFxSettings { spells, hits; GlowLook burning, asleep; static parse(toml, source); };
struct FigureGlow { Vec3 hand, rim, fill; std::array<u32, 4> handBones; bool active(); };   // vormultipliziert
class FigureGlowState { flash(look); update(seconds); glow(casting, stages, state, time); };
MeshRenderer::drawSkinned(..., const FigureGlow& glow = {});  Engine::figureGlow(who), spellFx()
```
- **Shader:** nur die `SKINNED`-Varianten von `mesh.vert`/`mesh.frag`. Das Handgewicht ist die Summe der
  Skin-Gewichte auf den Knochen in `uGlowBones` (Bitmaske über 128 Knochen), über `smoothstep(0,55; 0,95)`, damit
  der Übergang am Ellbogen zum Oberarm nicht mitleuchtet. Die Engine setzt je nach `arm` des Zaubers
  `lowerarm_l` bzw. `lowerarm_r` und alles darunter (Hand, Finger), bei `both` beide. Dazu `uGlowRim · (1 − n·v)⁴` und `uGlowFill`, additiv vor dem Nebel; der Bloom
  macht den Schein. Ohne Glühen bleibt das Bild bytegleich.
- **Welcher Arm** (`arm` = `left`, `right`, `both`, Vorgabe `left`): der, mit dem der Wurf-Clip wirkt. Seit
  figuren #409 wirkt der ganze mag-Satz links, und die Rune liegt in der linken Hand (`kMagicSocket` =
  `socket_hand_l`); `t_cast_self` und `t_cast_area` mit beiden. Also Feuerpfeil, Schlaf, Schrecken, Telekinese
  `left`, Heilung `both`.
- **Daten:** `[glow.<spell>]` (Feuerpfeil orange, Heilung grün, Schlaf, Schrecken und Telekinese blau; je
  Aufladestufe +50 %), `[hit.fire]`/`[hit.magic]` (0,3 s Aufblitzen, linear ausklingend; ein schwächerer Treffer
  ersetzt ein stärkeres Aufblitzen nicht), `[state.burning]` (orange, pulsiert zweimal je Sekunde),
  `[state.asleep]` (schwach blau). Zauber ohne Eintrag leuchten nicht (Beschwörung, Verwandlung).
- **Wann:** der Held, solange `m_heroCast` läuft (Aufladen, Wurf-Clip, Telekinese); NPCs während `Creature::cast`;
  Aufblitzen bei jedem Zaubertreffer (`spellHit`), nicht bei den Brand-Ticks und nicht im Nahkampf (Entscheidung
  10); Brennen und Schlaf als Zustand. Schattenpässe ohne Glühen.
- **Tests:** `tests/render/test_spell_fx.cpp` (Daten, Fehler, Stufen, Ausklingen, Pulsieren),
  GPU `test_spell_glow.cpp` (Hand nur auf ihrem Knochen, Fläche überall, ohne bytegleich),
  `tests/runtime/test_engine_spell_glow.cpp` (Feuerpfeil: orange Hand beim Wirken, Treffer 0,3 s).
  Prüfbilder `C:\GotharData\review\m17-glow`.

### Teil V – Verzerrung
- **Was:** ein Versatz-Puffer (RG16F, halbe Auflösung), in den „Verzerrer“ geschrieben werden; der Post-Pass liest
  das HDR-Bild an den versetzten Stellen, vor Bloom und Farbkorrektur. Dieselbe Technik wie das Unterwasser-Wabern
  (W3), aber örtlich.
- **Verzerrer als Partikel:** neues Feld `distort` in `data/fx/*.toml` (0 = keiner, Vorgabe), dazu `distort_shape` =
  `haze` (Rauschen, steigt auf), `ring` (Druckwelle, wächst über die Lebenszeit) oder `swirl` (Wirbel).
  Ein Emitter mit `distort` zeichnet seine Teilchen zusätzlich in den Versatz-Puffer (eigener Shader
  `particle_distort.frag`, tiefengetestet gegen die Szene, additiv). So hängen Hitzeflimmern, Druckwelle und
  Wirbel an den bestehenden Effekten:
  - `firebolt` (Spur, haze);
  - `impact_fire` (ring);
  - Aufladen ab Stufe 2 (swirl an der Hand, neuer Effekt `invest_swirl`);
  - `summon` (haze);
  - nach Frage 13 auch `fire` (Lagerfeuer, Herde, Brennende).
- **Bild-Wabern des Helden** (Frage 12): eine Stärke im `PostSettings` (wie Unterwasser), 0,5 s beim Verwandeln.
- **Option:** `[render] spell_distortion` (an), Optionen → Grafik „Zauber-Verzerrung“. Aus: der Puffer wird nicht
  gezeichnet, das Bild ist bytegleich zu heute.
- **Budget:** ≤ 0,2 ms bei 1600×900 (halbe Auflösung, nur wenn ein Verzerrer sichtbar ist; sonst 0, der Pass fällt
  weg). Passzeit `distort` in `PassTimes`.
- **Tests:**
  - CPU: `distort`-Felder in `test_particles.cpp`;
  - GPU `test_post.cpp`: ein leerer Puffer ändert nichts, ein Ring verschiebt Pixel nur in seinem Radius;
  - GPU `test_particles.cpp`: Verzerrer hinter einer Wand schreiben nichts;
  - `test_engine_render.cpp`: Option aus → kein Pass `distort`, an und Feuerpfeil im Flug → Pass gezeichnet.
  - Prüfbilder: Feuerpfeil vor einer Hauswand (Flimmern), Einschlag-Ring, Aufladen Stufe 3, Lagerfeuer.

### Teil V – umgesetzt (`Distortion.hpp`, `particle_distort.frag`, `post.frag`)
```cpp
enum class DistortShape { Haze, Ring, Swirl };  parseDistortShape(text);  Vec2 distortOffset(shape, p, strength, age);
kDistortHaze 0,004, kDistortRing 0,01, kDistortSwirl 0,006 (Bildanteile bei Stärke 1); kWobbleSeconds 0,5, kWobbleAmount 0,006
class DistortionTarget { begin(device, scene); texture(); };          // RGBA16F, teilt die Tiefe der Szene
EmitterDef::distort, distortShape, distortSize, with;  ParticleSystem::collectDistortion(out);
ParticleRenderer::drawDistortion(device, camera, particles);  PostSettings::distortion, wobble, wobbleTime
Engine::distortionDrawn(), wobble();  gothar --fixed-step (1/60 s je Frame, Prüfbilder zum Vergleich)
```
- **Puffer:** abweichend vom Plan in voller Auflösung (RGBA16F, Versatz in rg), weil er so die Tiefe der Szene
  mitbenutzen kann: Verzerrer hinter einer Wand schreiben nichts. Er wird nur gezeichnet, wenn ein verzerrendes
  Teilchen lebt und `[render] spell_distortion` an ist; sonst fällt der Pass weg und das Bild ist bytegleich.
  Passzeit `distort`.
- **Formen** (`particle_distort.frag` = `distortOffset`, über das Quad −1..1, außerhalb des Kreises nichts):
  `haze` flimmert (Sinus über Ort und Alter, zum Rand schwächer), `ring` schiebt nach außen, wo der Ring gerade ist
  (Radius = Alter, klingt mit dem Alter aus), `swirl` dreht tangential. Dunst und Wirbel werden über die Lebenszeit
  schwächer, Ringe über das Alter. Größte Verschiebung etwa 1 % der Bildbreite (Entscheidung 11).
- **Daten** (`data/fx/*.toml`): `distort` 0..4, `distort_shape`, `distort_size` (Faktor auf die Teilchengröße),
  `with = [...]` (Begleit-Effekte, die `startEffect` mitstartet). Feuerpfeil-Spur Dunst (Größe ×4), Einschlag
  `impact_fire` mit `with = ["impact_ring"]` (ein unsichtbares Teilchen, Ring 2,5 m, 0,3 s), Beschwörung und
  Verwandlung (`summon`) Dunst, `fire` (Lagerfeuer, Herde, Brennende) Dunst 0,5; Fackeln nicht (Entscheidung 13).
  Aufladen ab Stufe 2: `invest_swirl` an der Hand (endet mit dem Aufladen, spätestens nach 8 s).
- **Wabern des Bildes** (Entscheidung 12): 0,5 s beim Verwandeln in ein Tier und zurück, im Post-Pass.
- **Option:** `[render] spell_distortion` (an), Optionen → Grafik „Zauber-Verzerrung“; aus auch ohne Wabern.
- **Tests:** `tests/render/test_distortion.cpp` (Felder, Begleiter, Fehler, Sammeln und Ausklingen, Formen und
  Grenzen, gelieferte Effekte), GPU `test_distortion.cpp` (leerer Puffer bytegleich, Ring verschiebt nur in seinem
  Umkreis, hinter einer Wand nichts, Wabern), `test_engine_render.cpp` (Pass nur mit verzerrendem Effekt in Sicht,
  aus: keiner, Fackel: keiner). Prüfbilder `C:\GotharData\review\m17-distortion` (aus/an/Differenz ×8 mit
  `--fixed-step`).

### Reihenfolge
G vor V (G ist klein und unabhängig); beide nach Teil T oder parallel dazu, je ein PR.

## Plan M17: Grasfelder und Vegetations-Instancing (freigegeben 2026-11-23)
Stand: **Plan freigegeben** (Projektinhaber, 2026-11-23; alle Vorschläge übernommen). Roadmap M17 „Vegetation: Instancing, Wind-Animation, Grasfelder“. Die
Wind-Animation ist fertig (Teil W, „Wind“ oben); offen sind Grasfelder und Instancing. Eine neue Bibliothek ist nicht
nötig, eine ADR deshalb auch nicht. Die Weltdatei bekommt ein Feld dazu (Teil G2, additiv). Die Entscheidungen des
Projektinhabers stehen am Ende, nummeriert. Reihenfolge: G1, G2 (Vertrag mit welt vorher über den Koordinator), G3, V.

### Ausgangslage
- **Gelände Leonberg:** 2 × 2 km, Zellen 1 m, sieben Splat-Schichten: Wiese, Kopfstein, Kies, Matsch, Waldboden, Acker,
  Fels. Die Wiese ist heute nur Textur.
- **Vegetation als Vobs** (welt W6): Leonberg hat ~5100 Pflanzen als Modelle, darunter 2201 Obstbäume, 687
  `grass_tuft`, 290 `grass_patch` (3 × 3 m), 304 `weeds`, 250 `reed` und ~550 Büsche.
  - Sie laufen durch den normalen Modellweg: Multi-Draw, Instanzen gleicher Modelle (E3), LOD-Stufen und
    Kategorie-Culling (E4).
  - Ihr Wind kommt aus `extras.wind` (Vertrag welt, Teil W).
- **Fehlt:** Flächiges Gras, das Wiesen, Gärten und Ränder füllt, ohne dass welt jede Staude als Vob setzt.

### Ziel
Wiesen und Gärten wirken bewachsen wie in einem Gothic-Bild: niedrige bis kniehohe Halme in Büscheln, die im Wind
gehen und mit der Entfernung weich verschwinden. Kein Kollidieren, kein Spielfeld-Element. Die Kosten bleiben
begrenzt und sind über eine Qualitätsstufe einstellbar.

### Teil G1 – Grasrenderer (render)
- **Verfahren:** GPU-Instancing von **Büscheln** (ein Büschel = 5–9 Halme, 2 Stufen: nah 3D-Halme ~40 Dreiecke, mittel
  2 gekreuzte Karten 4 Dreiecke).
  - Die Büschel-Meshes erzeugt der Renderer prozedural, Textur-Assets braucht es nicht. Halmfarbe aus einer
    Farbtabelle je Splat-Schicht plus Rauschen.
  - Alpha-Test nur bei den Karten, mit Alpha-to-Coverage wie bei der Vegetation.
- **Kacheln:** Die Welt wird in 16 × 16-m-Kacheln geteilt. Für jede Kachel im Umkreis erzeugt die CPU **einmal** die
  Instanzliste: Position, Drehung, Höhe, Farbton; 16 Byte je Büschel.
  - Gewürfelt wird deterministisch aus den Kachelkoordinaten, das Bild bleibt also stabil.
  - Grundlage sind die Splat-Gewichte (Teil G2), die Höhe aus dem Heightfield, Löcher und Neigung (über 35° kein Gras).
  - Die Kacheln liegen in einem Ringpuffer um die Kamera. Neue Kacheln baut die CPU verteilt über mehrere Bilder,
    höchstens 2 je Bild (auf dem Job-System, sobald es eins gibt).
- **Zeichnen:**
  - Je Stufe ein `drawInstanced` über alle sichtbaren Kacheln.
  - Kacheln außerhalb des Sichtkegels fallen weg.
  - Im Alpha-Test-Durchgang nach der deckenden Geometrie.
- **Dichte und Sichtweite** nach `[render] grass` = `off` | `low` | `medium` | `high` (Optionen → Grafik):

  | Stufe | Umkreis | Büschel/m² (Wiese voll) | 3D-Halme bis | Schatten |
  |---|---|---|---|---|
  | low | 20 m | 1,5 | 8 m | keine |
  | medium (Vorgabe) | 35 m | 3 | 12 m | keine |
  | high | 50 m | 5 | 20 m | nächste Kaskade, bis 15 m |

  Vorgabe auf Intel UHD ist `low`, wie bei `multi_draw`.
- **Ausblenden:** Auf den letzten 25 % des Umkreises schrumpfen die Büschel zum Boden, dazu dithert die Dichte aus. So
  ploppt nichts. Der Übergang von 3D-Halmen zu Karten wird überblendet: beide Stufen über 2 m, gemischt mit Dither.
- **Wind:** derselbe Wind wie Teil W.
  - Gewicht `grass` (linear vom Fuß), Richtung und Böen aus den Wind-Uniforms, Phase je Büschel aus der Lage.
  - Gras und `grass_patch`-Modelle bewegen sich gleich. Bei `[render] wind = false` steht das Gras.
- **Licht:**
  - Die Halme bekommen die Normale des Geländes (ein Feld sieht dann nicht „gestreift“ aus), Spitzen etwas heller,
    am Fuß dunkler (Kontaktschatten).
  - Sonnenschatten des Geländes und der Häuser werden empfangen. Gras wirft selbst keinen Schatten (außer `high`).
  - Nachts und im Nebel wirkt das normale Licht.
- **Ausnahmen:**
  - Kein Gras in Innenzonen, unter Wasser (`water`-Vobs), auf Wegen des Wegnetzes (1,2 m breit) und unter den
    Grundflächen von Häusern und Mobs.
  - Die Grundflächen kommen aus der Kollision: ein Strahl je Büschel nach unten beim Bau der Kachel. Liegt
    Geometrie über 5 cm über dem Gelände, entfällt das Büschel.
- **Kollision:** keine. Gras hält niemanden auf und verdeckt keine Wahrnehmung.

### Teil G2 – Wo Gras wächst (Vertrag mit welt)
- **Je Splat-Schicht** eine Zeile in `data/grass.toml` (engine-Daten): Dichte 0..1, Höhe [min, max], Farbe [unten, oben].
  - Vorschlag: Wiese 1,0 (0,25–0,6 m), Waldboden 0,25 (kurz), Acker 0 (Teil G4), Matsch 0,1, Kies/Kopfstein/Fels 0.
  - Die Schicht wird über ihren **Namen** in der Weltdatei gefunden (`terrain.layers[].name`). Die Namen sind damit Teil
    des Vertrags; Leonberg und das Testlager nutzen sie schon.
- **Optional `terrain.grass_mask`** (neues Feld im `terrain`-Block, world.md): ein 8-bit-Bild in Auflösung der
  Splatmap, Wert = Faktor auf die Dichte (0 kein Gras, 255 volle Dichte).
  - welt erzeugt es aus OSM-Flächen: Wiese, Garten und Park voll, Weg- und Straßenränder ein Streifen von 1 m mit halber
    Dichte. Dazu Höhe: kniehoch auf `meadow`, kurz in Gärten und im Schlossgarten (Rasen).
  - Ohne Maske gilt nur die Splatmap (Testlager, ältere Welten).
- **Bestehende Vobs bleiben:** `grass_tuft` an Mauerfüßen, `grass_patch`, `weeds`, `reed` setzen Akzente. welt kann die
  flächigen `grass_patch` auf Wiesen später weglassen, wenn das Gras sie ersetzt (Frage 6).
- Der Vertrag (Schichtnamen, Maske) kommt in `docs/coordination.md`. welt wird vor der Umsetzung gefragt.

### Teil G3 – Editor und Werkzeuge
- Die Maske lässt sich im Editor malen: ein Pinsel „Gras“ neben den Höhen- und Splat-Pinseln (M16 Teil F),
  Undo als Befehl. Die Datei schreibt der Editor zurück; welts Generator überschreibt sie beim nächsten Lauf, außer der
  Pinsel arbeitet in einer eigenen Überlagerung (Frage 9).
- Debug-Fenster „Grass“: Kacheln, Büschel, Dreiecke, Zeit für den Kachelbau; F2 zeichnet die Kachelgrenzen.

### Teil V – Vegetations-Instancing (Modelle)
- **Messung zuerst** (Perf-Szenario `feld`, neu in `perf.toml`: Stadtrand mit Obstwiesen; dazu `markt`). Dabei
  Draw-Befehle, Instanzen, CPU-Zeit für das Sammeln der Draws und GPU-Zeit der Vegetation getrennt.
- **Wenn die CPU-Seite zählt**, also das Sammeln von ~5100 Pflanzen je Pass:
  - Vegetation-Vobs kommen in statische **Instanz-Puffer je Modell und Zelle** (64 m). Sie werden einmal gebaut, wenn
    die Welt lädt oder sich ändert (Editor, Hot-Reload).
  - Gezeichnet wird je Zelle und Modell ein `drawInstanced`. Pro Pflanze gibt es dann keine Arbeit mehr je Bild.
  - Sichtbarkeit je Zelle, LOD je Zelle nach dem Abstand zur Zellmitte. Schatten wie heute, kleine Pflanzen nur in den
    ersten zwei Kaskaden.
- **Wenn nicht:** nur das Schatten-Kriterium (kleine Pflanzen aus fernen Kaskaden) und der Messbericht, Rest
  zurückgestellt.
- Bäume als Impostoren (Billboards in der Ferne) gehören nicht in diesen Plan.

### Teil G4 – Felder (optional)
- Acker als Getreide oder Stoppeln im selben Renderer (Büschel „Halm-Reihe“, gerichtet nach der Ackerrichtung aus der
  Maske). Nur wenn der Projektinhaber es will (Frage 7).

### Budget (RTX 3080 Laptop, 1600 × 900; Intel UHD mit `low`)
- Gras `medium`: GPU ≤ 0,8 ms im Szenario `feld`, ≤ 0,4 ms auf dem `markt` (wenig Wiese). CPU ≤ 0,3 ms je Bild für
  Kacheln und Draws, Kachelbau ≤ 1 ms verteilt.
- Speicher: 35 m Umkreis ≈ 3850 m² × 3 Büschel × 16 B ≈ 185 KB Instanzdaten (Ring mit Reserve ~0,5 MB).
- Intel UHD `low`: ≤ 1,5 ms GPU. Das gesamte Bildbudget aus perf.md bleibt bindend; reißt es, sinkt die Vorgabe-Stufe.

### Tests und Prüfbilder
- **CPU, render-frei:**
  - Kachelbau ist deterministisch (gleiche Kachel, gleiche Liste).
  - Die Dichte folgt dem Splat-Gewicht und der Maske. Kein Gras auf Kopfstein, in Löchern, unter einem Dach, auf
    Wegnetz-Kanten, in Innenzonen, unter Wasser und an Hängen über 35°.
  - Der Ring baut höchstens 2 Kacheln je Bild.
- **GPU:**
  - Mit `grass = off` zeichnet nichts.
  - `medium` zeichnet Gras auf der Wiese des Testlagers und keins auf dem Weg (Bildvergleich in Bereichen).
  - Wind bewegt die Spitzen, nicht den Fuß.
  - Fern ausgeblendet: keine Instanzen jenseits des Umkreises.
- **Prüfbilder** für den Projektinhaber (Kameras außerhalb von Gebäuden, `--screenshot`): Leonberger Stadtrand mit
  Obstwiese (Mittag und Abend), Schlossgarten, Testlager-Wiese, Feldweg bei Wind. Jeweils `low`, `medium` und `high`.
- **Perf:** Szenario `feld` mit Budget, Vorher/Nachher-Bericht in `docs/perf/`.

### Reihenfolge und Aufwand
| Teil | Inhalt | Aufwand |
|---|---|---|
| G1 | Grasrenderer, Kacheln, Wind, Ausblenden, Option | 2–3 Tage |
| G2 | `grass.toml`, Maske im Weltformat, Ausnahmen | 1 Tag (+ welt für die Maske) |
| V | Messung, ggf. Instanz-Puffer je Zelle | ½–2 Tage |
| G3 | Editor-Pinsel, Debug-Fenster | 1 Tag |
| G4 | Felder (optional) | 1 Tag |

### Entscheidungen des Projektinhabers (2026-11-23, alle nach Vorschlag)
1. **Wie dicht und wie hoch?** Gothic 1 hatte fast nur einzelne Büschel. **Entschieden:** Wiesen knöchel- bis kniehoch und
   locker (Boden schimmert durch), keine geschlossene Rasendecke. Im Ort nur an Rändern und in Gärten.
2. **Sichtweite:** **Entschieden:** `medium` 35 m mit weichem Ausblenden; dahinter trägt die Wiesen-Textur. Kein Gras bis
   zum Horizont.
3. **Blumen:** **Entschieden:** ein kleiner Anteil (etwa 5 %) Wiesenblumen-Büschel (weiß, gelb, blau) auf Wiesen, nicht
   in Gärten.
4. **Weicht Gras dem Helden und den NPCs?** **Entschieden:** ja, leicht: Halme im Umkreis von 0,8 m um Figuren biegen weg
   (Shader, bis 16 Figuren nah der Kamera). Als eigener kleiner Schritt nach G1.
5. **Gegenstände im Gras:** Ein liegender Apfel kann im hohen Gras verschwinden. **Entschieden:** Gras um liegende Items
   (0,5 m) auf ein Drittel kürzen, damit man sie noch sieht. Der Fokus hebt sie ohnehin hervor.
6. **Grasflecken-Modelle von welt:** **Entschieden:** `grass_patch` auf Wiesen ersetzt das neue Gras; welt entfernt sie
   dort nach G2. Büschel an Mauerfüßen (`grass_tuft`), Unkraut und Schilf bleiben.
7. **Äcker:** Getreide, Stoppeln oder nackte Erde? **Entschieden:** vorerst nackte Erde (Acker-Textur); Getreide als
   späterer Teil G4, wenn gewünscht.
8. **Schatten vom Gras:** **Entschieden:** keine eigenen Schatten außer in der Stufe `high`; dunklere Halmfüße genügen.
9. **Maske malen im Editor:** **Entschieden:** ja, als Überlagerung zur generierten Maske, damit welts Generator Handarbeit
   nicht überschreibt.
10. **Vorgabe-Stufe:** **Entschieden:** `medium`, auf Intel UHD `low`.

## Offene Fragen
- Bindless-Texturen (`GL_ARB_bindless_texture`) optional.
- **Dual-Quaternion-Skinning** (Hinweis figuren, 2026-10-03): Lineares Blend-Skinning verliert in extremen Posen
  Volumen an Schulter und Ellbogen (Beule bei Arm nach hinten oben, z. B. Klettern; Gewichte helfen nicht).
  Abhilfe: DQS im Skinning-Shader (Knochen als Dual-Quaternionen, Variante `SKINNED_DQ`), ggf. nur für
  Menschen. Entscheidung, sobald echte Clips (F4) es noch zeigen.
- **Spiegelnde Fenster** (Wunsch Projektinhaber, „Raytracing“): Plan ohne Vulkan unten, „Plan M17: Spiegelnde Fenster“. Optionen:
  - **Reflexions-Proben bzw. Cubemaps je Zone** (vorberechnet oder selten aktualisiert, mit Parallaxen-Korrektur
    für Räume/Straßenzüge): günstig, auf jeder Hardware.
  - **Screen-Space-Reflections:** dynamisch, aber nur was auf dem Bild ist, Lücken am Rand; gut in Kombination mit
    Proben als Rückfall.
  - **Echtes Raytracing** nur mit dem optionalen Vulkan-Backend (eigene ADR); OpenGL bietet kein Hardware-Raytracing.
  - Dazu ein Material-Merkmal „spiegelnd“ (Glas) in den Modellen der Welt-Spur.

## Plan M17: Spiegelnde Fenster ohne Vulkan (freigegeben 2026-11-23)
Auftrag des Projektinhabers (über den Koordinator, 2026-11-23): Roadmap M17 „Spiegelnde Fenster“ ohne das
Vulkan-Backend. Verfahren vergleichen, Kosten, Teile, Tests, Prüfbilder, Gefühlsfragen. **Freigegeben** vom
Projektinhaber (2026-11-23): alle 10 Fragen nach Vorschlag; umgesetzt **nach** Schloss und Dungeon (dungeon.md).
**Berührt einen Vertrag mit welt:** ein eigenes Material für die Scheiben (siehe „Vertrag mit welt“).

### Ausgangslage
- **Fenster heute** (`tools/worldgen`, `buildings/medieval.py`): In lod0 ist ein geschlossenes Fenster eine
  zurückgesetzte, dunkle Fläche mit Laibung im Material `frame` (dasselbe Material wie die Rahmen). In lod1/lod2 ist es
  eine flache dunkle Fläche 1 cm vor der Wand. Offene Fenster der begehbaren Räume (W7) haben keine Scheibe: Laibung,
  Fensterkreuz, Läden.
- Leonberg: 1405 Häuser mit vielen Fenstern, dazu Kirche und Schloss (Bleiglas, teils verglaste Türen).
- **Was die Engine kann:** SSR auf dem Wasser (W2, `water.frag`; Strahl im Bildraum, 32 Schritte, nur `high`; seit F3 in `common/ssr.glsl`),
  Himmelsfarben aus `background.frag`, Fresnel und Glanz in `common/lighting.glsl` (Nässe, N), Tiefen-Vorpass (P3).
  Es gibt keine Cubemaps und keine Reflexions-Proben.
- **Historisch** (Leonberg um 1700, `leonberg-stil.md`): kleine Scheiben, oft Butzen- oder Rautenglas in Bleiruten,
  leicht grünlich und wellig. Solche Scheiben spiegeln verzerrt und schwach. Das passt zu Gothic und spart Aufwand:
  Eine exakte Spiegelung ist weder nötig noch stimmig.

### Verfahren im Vergleich
| Verfahren | Was spiegelt sich | Kosten (1600×900, RTX 3080 Laptop) | Grenzen |
|---|---|---|---|
| **A Himmel + Glanz** | Himmel nach Tageszeit und Wetter, Sonnenglanz, Fresnel; Scheiben-Unebenheit aus Rauschen | ≈ 0 (ein Zweig in `mesh.frag`) | keine Häuser, keine Menschen |
| **B Reflexions-Proben (Cubemaps)** je Straßenzug | Himmel und gegenüberliegende Häuser, mit Kasten-Parallaxe | Aktualisieren verteilt: eine Würfelseite je Frame ≤ 0,3 ms; Lesen ≈ 0,1 ms; Speicher 64² × 6 RGBA16F mit Mips ≈ 0,13 MB je Probe, 200 Proben ≈ 26 MB | statisch (keine NPCs), ungenau abseits der Probe, Platzierung nötig |
| **C SSR** wie beim Wasser | alles, was auf dem Bild ist, auch NPCs und Bewegung | ≈ 0,4–0,6 ms, nur wo Glas im Bild ist | senkrechte Scheiben spiegeln meist, was hinter der Kamera liegt: oft Lücken |
| **D Kombination A + B + C** | B als Grundlage, C darüber, wo der Strahl trifft, A als letzter Rückfall | Summe je nach Stufe | Aufwand am größten |
| (Je Haus eine Probe) | wie B, genauer | 1405 Proben: zu viel Speicher und Aktualisierung | verworfen |
| (Planare Spiegel) | exakt | ein weiteres Rendern der Szene je Fassadenebene | verworfen (wie beim Wasser) |

**Vorschlag: D in drei Stufen**, eine Grafik-Option `render.window_reflections`:
- `low` = A (auf jeder Hardware, auch Intel UHD);
- `medium` = A + B (Vorgabe);
- `high` = A + B + C.
- `off` = die heutigen dunklen Flächen, bytegleich.

### Teile (je ein PR)
1. **F1 Glas-Material und Stufe A**
   - `asset::MaterialInfo`: `extras.glass` (bool) und `extras.glass_tint`, wie beim Wind aus den glTF-Extras gelesen
     (`GltfExtras.cpp`, `.g7mesh` Version 5).
   - `mesh.frag` (Zweig nur für Glas): Grundfarbe sehr dunkel (dahinter ist es dunkel); Fresnel nach Schlick (f0 0,04);
     gespiegelter Himmel mit derselben Funktion wie `background.frag`; Sonnenglanz.
   - Butzen- bzw. Rautenglas: Normalenstörung aus Zellen-Rauschen (eine Wölbung je kleiner Scheibe) und eine Bleirute
     als dunkles Gitter.
   - Nachts schwach. Optional ein warmer Schimmer, wenn im Raum dahinter ein Licht brennt (Frage 4).
   - Tests: CPU Fresnel, Extras lesen (Fehler: still bzw. Vorgabe); GPU – eine Glasfläche spiegelt hellen Himmel, aus
     ist bytegleich.
2. **F2 Reflexions-Proben (Stufe B)**
   - `render::ReflectionProbes`: Proben als Cubemap-Array (64², Mips für die Unschärfe). Gezeichnet werden
     Gelände, statische Modelle (gröbste LOD) und Himmel; keine Figuren, keine Partikel.
   - **Platzierung** automatisch beim Laden der Welt: entlang des Wegnetzes etwa alle 20 m in 2,5 m Höhe, dazu je Platz
     eine. Zusammengelegt, wenn näher als 10 m. Optional welts Marker `VOB_PROBE_*` (Frage 9).
   - Je Probe ein Einflusskasten aus den umliegenden Fassaden für die Parallaxen-Korrektur.
   - **Aktualisieren:** beim Laden alle (Ladebildschirm); danach eine Würfelseite je Frame im Umkreis von 80 m, neu nach
     der Tageszeit alle 10 Spielminuten und bei Wetterwechsel. Weiter entfernte Proben warten.
   - Glas wählt die nächste Probe (Mittelpunkt der Instanz), weich überblendet zur zweitnächsten.
   - Tests: CPU – Platzierung deterministisch und Abstände; GPU – ein heller Würfel vor einer Glasfläche erscheint in
     der Probe, eine Probe weiter weg zählt nicht; das Budget je Frame wird gehalten.
3. **F3 SSR auf Glas (Stufe C)**
   - Die Strahl-Funktion aus `water.frag` wandert nach `common/ssr.glsl` und wird gemeinsam genutzt.
   - Für Glas: kurzer Strahl (16 Schritte, höchstens 30 m), Treffer überblendet auf die Probe; am Bildrand und bei
     Fehlstellen gilt die Probe.
   - Tests: GPU – eine Figur vor der Scheibe erscheint in ihr, wenn sie auf dem Bild ist; ohne Treffer bleibt die Probe.
4. **Abschluss:** Option im Menü (Grafik, „Fensterspiegelung“: aus/niedrig/mittel/hoch), Passzeiten `probes` und
   `glass`, render.md, Prüfbilder.

### Budget
| Stufe | Ziel |
|---|---|
| low (A) | ≤ 0,05 ms |
| medium (A + B) | ≤ 0,3 ms je Frame (Aktualisierung verteilt), ≤ 32 MB |
| high (A + B + C) | ≤ 0,8 ms |

Überschreitet eine Stufe ihr Budget, werden Proben gröber bzw. seltener aktualisiert; das Budget wird nicht erhöht.

### Vertrag mit welt (neu, Vorschlag)
- Die **Scheibe** eines geschlossenen Fensters wird ein **eigenes glTF-Material** mit `extras.glass = true` (Name
  frei, Vorschlag `window_glass`), getrennt von `frame` (Rahmen und Laibung bleiben `frame`).
- Optional `extras.glass_tint` [r, g, b] (Vorgabe leicht grünlich) und `extras.glass_pattern` = `bullseye`
  (Butzen), `diamond` (Rauten in Blei) oder `plain`.
- **Wo:** lod0-Scheiben und die flachen Fensterflächen von lod1. In lod2 nicht, dort bleiben sie dunkel. Offene
  Fenster haben keine Scheibe.
- **Kirche und Schloss:** dasselbe für ihre Glasflächen. Farbiges Bleiglas ist eine Frage für später.
- **figuren** (Laternen, Fläschchen): nicht betroffen; Glas an Gegenständen bleibt durchscheinend wie heute.
- Zeile in `coordination.md` erst nach Freigabe; welt liefert die Markierungen, die Engine liest sie wie den Wind.

### Prüfbilder (je aus / an / Differenz, mit `--fixed-step`)
- Marktplatz, Fassadenreihe am Tag;
- Abendrot (Himmelsfarbe in den Scheiben);
- Nacht mit Kerzenlicht dahinter (falls Frage 4 ja);
- Regenwetter;
- Stufen low/medium/high nebeneinander;
- Kamera immer außerhalb der Häuser.

### Gefühlsfragen – entschieden (Projektinhaber 2026-11-23: alle nach Vorschlag)
1. **Stärke:** Vorschlag **dezent**: frontal etwa 4 % (dunkle Scheibe, man ahnt den Himmel), schräg bis etwa 50 %
   (Fresnel). Kein spiegelglattes Glas.
2. **Glasart:** Vorschlag **Butzen- und Rautenglas wie um 1700**: kleine gewölbte Scheiben in Bleiruten, leicht grünlich;
   die Spiegelung ist dadurch zerstückelt und weich.
3. **Was sich spiegelt:** Vorschlag: überall Himmel und die Häuser gegenüber (Proben); Menschen und Bewegung nur in der
   Stufe „hoch“ und nur, wenn sie auf dem Bild sind.
4. **Nachts:** Vorschlag: kaum Spiegelung. Stattdessen ein **warmer Schimmer** in den Scheiben von Räumen, in denen ein
   Licht brennt (Kerze, Herd). In begehbaren Häusern ist das bekannt; die übrigen Häuser bekommen ihn zufällig, je
   nach Tageszeit (wer noch wach ist).
5. **Von außen hinein:** Vorschlag **nein**: Geschlossene Fenster bleiben undurchsichtig (Gothic-Stil, kein Innenraum
   nötig). Offene Fenster zeigen weiter den Raum.
6. **Von innen hinaus:** Vorschlag: Scheiben von innen milchig hell nach dem Tageslicht, ohne Spiegelung.
7. **Welche Gebäude:** Vorschlag alle Häuser, Kirche und Schloss. Farbiges Kirchenglas später als eigener Wunsch.
8. **Qualitätsstufen:** Vorschlag `medium` als Vorgabe (Himmel + Proben), `high` mit SSR, `low` nur Himmel, `off` wie
   heute.
9. **Proben setzen:** Vorschlag automatisch aus dem Wegnetz; welt kann an wichtigen Plätzen eigene Marker setzen
   (`VOB_PROBE_*`), muss aber nicht.
10. **Regen:** Vorschlag: nasse Scheiben glänzen stärker (Nässe aus Teil N). Tropfen und Schlieren auf dem Glas nicht.

## Partikel (M12 Teil A, umgesetzt) – `Particles.hpp`
- **Emitter als Daten:** `data/fx/<name>.toml` (Version 1): `sprite` (`soft`, `smoke`, `spark`), `blend` (`additive`,
  `alpha`), `rate` je Sekunde und/oder `burst`, `duration` (0: bis gestoppt), `lifetime`, `speed` ([min, max]),
  `direction` und `spread` (Kegel, Grad), `radius` (Startkugel), `gravity` (m/s² nach unten; negativ: steigt), `drag`,
  `size` ([bei Geburt, beim Tod]), `color_start`/`color_end` (sRGB, Alpha); optional `[light]` (`color`, `range`,
  `intensity`, `flicker`) – das Licht folgt dem Emitter und geht in die Punktlichter des Bildes ein. Fehler nennen
  Datei und Schlüssel.
- **Simulation** auf der CPU (`ParticleSystem`, im festen Schritt): Emitter starten (`spawn`), wandern (`move`, die
  Teilchen bleiben), hören auf (`stop`; weg, wenn das letzte Teilchen vergeht); höchstens 2048 Teilchen je Emitter.
- **Darstellung** (`ParticleRenderer`): ein Quad je Teilchen per Instancing (`Device::drawInstanced`, Ecken aus
  `gl_VertexID`), zur Kamera gedreht; Funken längs ihrer Bewegung gestreckt. Erst Alpha-Teilchen (Rauch, von hinten
  nach vorn sortiert), dann additive; tiefengetestet, ohne Tiefe zu schreiben, ins HDR-Ziel nach den Modellen.
- **Sprites prozedural** (keine Textur-Assets): weicher Punkt, Rauch aus Rauschen, dünner Funke – ein Textur-Array.
- **Engine/Lua:** `fx(name, x, y, z[, dx, dy, dz])` → Nummer, `fx_move`, `fx_stop`, `fx_alive`;
  `Engine::startEffect`. Mitgeliefert: `fire`, `smoke`, `firebolt`, `impact_fire`, `heal`, `sleep`.

