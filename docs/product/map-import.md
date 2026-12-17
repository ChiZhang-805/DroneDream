# Desktop map upload contract

## Available maps

Open **Autonomy → Maps** to choose a scene. Each map below links to its geography, sources and simulation coverage.

- [Kumpula Campus](../../server/api/app/autonomy/assets/kumpula-campus/gazebo/README.md)
- [Meilahti Hospital Campus](../../server/api/app/autonomy/assets/meilahti-hospital-campus/gazebo/README.md)
- [Kalasatama Waterfront](../../server/api/app/autonomy/assets/kalasatama-waterfront/gazebo/README.md)
- [Vuosaari Harbour](../../server/api/app/autonomy/assets/vuosaari-harbour/gazebo/README.md)
- [Suomenlinna Sea Fortress](../../server/api/app/autonomy/assets/suomenlinna-sea-fortress/gazebo/README.md)
- [Uutela Coastal Forest](../../server/api/app/autonomy/assets/uutela-coastal-forest/gazebo/README.md)

## Import a map

The UI is a compact checklist, with no help prose or required/optional badges.
Technical requirements belong here and in the parser, not in the dialog.

| Slot | Cardinality | Input | Internal purpose |
| --- | --- | --- | --- |
| Map scene | Exactly one | `.ddpkg`, `.zip`, `.sdf`, `.world`, Open-RMF `.building.yaml` | The source geometry/world; mandatory for import |
| Models & textures | Zero or one directory | Referenced model/texture tree, retaining relative paths | Needed when a loose scene references external resources |
| Places & entrances | Zero or one JSON | `dronedream.map-semantic.v1` | Supplied geometry-linked names, entrances and handoff semantics |
| Navigation network | Zero or one JSON | `dronedream.map-graph.v1` | Supplied nodes/edges; no automatic flight qualification |

A complete DDPKG/ZIP uses only the scene slot. Its existing manifest, resources
and annotations are parsed by the existing Core adapters. For loose Open-RMF
input only scene/resources are shown: its converter generates its own semantic
and navigation representations. Loose Gazebo scenes allow the four separate
slots; supplemental JSON is not required merely to receive/import the scene.
Missing referenced resources or insufficient semantics are handled by the
existing parser/readiness system, not new duplicate client-side validators.

Each selected item is copied to the application's owned cache before its receipt
is returned. A check means bytes received, not selected and not flight-ready.
Cancelling a picker preserves the previous receipt. Replacing the primary scene
starts a fresh composition so another map's annotations cannot carry over.
Files remain received if later normalization fails.

Loose files are assembled into a source ZIP: `world.sdf` (or
`map.building.yaml`), original relative resource paths, `map-semantic.json` and
`navigation-semantic-graph.json`. For Gazebo, an internal manifest explicitly
selects the world entrypoint through the existing source-bundle adapter, so
scenery `model.sdf` files cannot misclassify the map as a vehicle. Duplicate archive paths are rejected rather
than silently overwriting resources. The ordinary import service owns parsing,
normalization, immutable version storage and readiness; an unqualified but
successfully imported version is listed without granting it flight authority.

After import, explicit AI analysis uses the existing authenticated, metered map
interpretation path and stores its result in the interpretation cache. Upload
does not invoke AI. This is grounded map understanding, not generation of missing
physical geometry/real door positions or a fabricated flight-ready route graph.

## 本地地图与原生查看

开发地图位于工作区的 `Build/CityMaps/<地图名>/`。每张地图打开 `scene/world.sdf` 即可查看 Gazebo 场景。场景的 `visual` 指向可视模型，`collision` 指向物理表面，两者可以共用网格。贴图要与网格、材质保持原来的相对路径。对于本地开发的校园包，`scene/` 对应本次构建的 `.ddpkg` 中 `normalized/map/gazebo/` 的内容。以后替换校园包时需要同步这一目录，避免打开旧网格。海宁目前仅在本地使用。

慕尼黑大礼堂的修订版位于 `Build/PhotoScenes/tum-downtown/photo-texture/`。在 Windows PowerShell 运行下列命令可打开与本轮验收一致的 Gazebo 场景。检查立面时可用 Blender 导入同目录的 OBJ，保留配套的 MTL 和 JPG。单独打开 `collision.stl` 可以查看物理表面。

```powershell
wsl -d DroneDreamRuntime --cd /mnt/q/DroneDream-Workspace/Build/PhotoScenes/tum-downtown/photo-texture/scene -- gz sim world.sdf
```

四张校园图另有可独立解压的 `gazebo.zip`。慕尼黑放在上面的 `photo-texture/`，UIUC、代尔夫特和海宁放在各自的 `Build/CityMaps/` 地图目录。完整解压，在解压目录运行 `gz sim world.sdf`，可移动视角查看带纹理的可视网格和碰撞场景。高斯外观位于 `gaussians/scene.ply`。慕尼黑另有已配准的 `facade.ply`；重现机载画面时需要按 `gaussians/appearance.json` 加载相应的坐标变换和外观层。四张图均已换目录校验 SDF，并用保存的七个 Gazebo 相机位姿逐帧复现高斯 RGB。记录见 `TestRuns/software/integration/campus-maps/portable-scenes.json`。

生成供桌面导入的高斯地图时，在 Agent Core 的 Python 环境中运行 `tools/simulators/export-scene.py`，额外传入 `--desktop-package <输出文件.ddpkg>`。它将与摄影记录匹配的高斯外观、相机视角及配准文件写入地图包，并重新计算整个包的内容摘要。导入后仍需对新摘要取得机型配对记录。验证自然语言任务时，还需核对本次任务实际送给模型的机载画面、模型回复和降落记录。

桌面 SIM build 2251 接受了四张图的导入，均要求提供配对验收记录。该版本中，慕尼黑和 UIUC 的 X500 Depth 配对测试在读取视觉网格时超时。两张图的 OBJ 分别约 143 MiB 和 73 MiB，旧 Runtime 读取器的单文件上限为 8 MiB。开发版的网格读取器已经在四个完整场景上运行通过。正式桌面包的实测结果见 `TestRuns/software/integration/campus-maps/sim-qualification.json`，开发版的场景读取结果见同目录 `scene-geometry.json`。

六张赫尔辛基图在各自目录的 `interactive/world.sdf` 提供交互版，同目录的 `scene.blend` 和 `scene.glb` 可用 Blender 打开。精细原件在 `scene/`。例如在本机运行 `wsl -d DroneDreamRuntime --cd /mnt/q/DroneDream-Workspace/Build/CityMaps/kumpula-campus/interactive -- gz sim world.sdf`。六张交互图均在 Gazebo 收到 RGB 和深度帧，各自测过一个方形试块的稳定接触点。与精细源面按 2 米网格对照的残余空洞数和高度误差见 `TestRuns/scenes/cities/<地图名>/interactive/validated/coverage.json`。单点接触结果只适用于该地表采样点。

在四张本地校园图上，`TestRuns/scenes/photos/<场景>/native-inspection/gaussian/gaussian.webp` 保存五个实测机位的高斯画面，配套的 `camera.json` 记录位姿、仿真时刻和高斯图像话题。海宁的证据目录名为 `haining-campus`。代尔夫特另用原始照片高斯模型从这五个机位采样，见同级 `registered-photos/comparison.jpg`。在大礼堂屋顶附近，条纹和树冠轮廓仍有明显破碎，该模型保留为本地对照。

## 校园近景重建

### 慕尼黑现有模型的细节上限

2026-11-15 对比了本地 TUM 实测源文件与开发包。可视 OBJ 的 951,285 个顶点、UV 坐标和 999,999 个三角面的顶点及 UV 索引逐项一致，8,192 × 8,192 的 JPG 文件哈希也一致。构建工具为显示增加了法线，另生成碰撞 STL。屏幕、原片和整张纹理图的分辨率分别表示不同的量；与近看墙面直接相关的是一米墙上能分到多少纹理像素。[TUM 航测原始数据](https://zenodo.org/records/15282970)

按三角面计算等效纹理密度 `8192 × √(UV 面积 / 模型面积)`，以实际表面积加权。法线距水平小于 15° 的近垂直表面，中位数为 **7.91 纹理像素/米**，第 10 至 90 百分位为 4.29 至 13.09。近水平表面的中位数为 11.23。前者相当于每约 13 厘米一个纹理像素。它描述整张图集对表面分配的像素，单面两个方向的拉伸、照片清晰度和遮挡还会影响可辨细节。不能据此为某一扇窗户指定精度。

目前准备了 191 张已标定的 5280 × 3956 原片。已有表面高斯实验包含约 1,027 万个高斯，只拟合颜色。24 张留出照片的平均 PSNR 从 14.14 升到 15.10 dB，其中镜头朝下偏角至少 75° 的四张仅从 7.82 升到 7.98 dB。评测在宽高各缩为四分之一时进行，留出仅针对这一轮颜色拟合，原始测绘模型可能使用过这些照片。这组结果提示要单测侧视和街面。数据见工作区 `Build/PhotoScenes/tum-downtown/surface-appearance/scene.json` 与 `Caches/maps/training-data/tum-downtown/views.json`。

### 从原片到立面

1. **确认哪一面真的被拍到。** 在测量坐标中选定墙面，把相机位置和镜头投影叠到网格上，剔除被屋顶或邻楼挡住的视线。再看原片里窗框是否清楚，同一墙段是否在几个独立机位重叠出现。COLMAP 建议从不同位置拍摄，使对象至少出现在三张重叠照片中。一个全景点转十个方向，适合作外观参考，恢复深度还需要相机位置变化形成的视差。[COLMAP 采集与重建指南](https://colmap.github.io/tutorial.html)
2. **优先用已有的独立观测。** 现有慕尼黑调查在 937 个已标定机位中找出 101 个可能看到大礼堂一处立面的机位，75 个还未进入当前选集。这是一个候选立面的投影范围，不能推断它们看清了截图这条街。先核对近距离斜视图，再查 TUM 发布的地面 Sony 相机立面照片、手持视频以及带建筑标识的立面激光扫描。逐块核对覆盖、拍摄时期和坐标。项目中另取的三张地面照片与 191 张航拍比对，573 对均未达到已有的重叠筛选条件。未经配准的照片继续作为参考。[TUM 地面影像](https://tum2t.win/datasets/im-street) · [TUM 地面移动扫描](https://tum2t.win/datasets/pc-mls)
3. **用实测几何定墙和路，再做纹理。** 对齐相机内参、畸变和米制坐标，用特征重投影和独立测量点查错位。利用多视角立体重建或配准的激光补齐静态表面，分别检查窗洞、屋檐、路面高差。按可见性、拍摄角度和实际像素密度选择纹理来源，给近景立面独立分配图集。车辆、行人和跨日期发生变化的树冠需要比较原片；只对确有变化的区域遮罩，在其他机位中找被遮住的表面。仍不可见的地方应标记缺测。光照与曝光从同一机位的照片校正，避免把阴影压暗两遍。[COLMAP 多视角重建](https://colmap.github.io/tutorial.html#multi-view-stereo) · [RobustSplat](https://fcyycf.github.io/RobustSplat/)
4. **对照训练两种表示。** 保留修好的带贴图网格作为 Gazebo 的视觉基准。在相同数据和相机上对照当前颜色拟合，以及由相机和测量几何初始化、允许表面调整的高斯模型。Horizon-GS 的空地联合训练适用于高空与近景都有原片的区块；2DGS 的深度和法线约束值得用于墙面与薄边。若几何已经稳定，仅在推近、拉远时出现闪烁，再考虑 Mip-Splatting 的尺度滤波。视觉网格、高斯相机和碰撞网格使用同一个米制变换。[原始 3DGS](https://repo-sam.inria.fr/fungraph/3d-gaussian-splatting/) · [Horizon-GS](https://city-super.github.io/horizon-gs/) · [2DGS](https://surfsplatting.github.io/) · [Mip-Splatting](https://niujinshuchong.github.io/mip-splatting/)

### 判断是否值得扩到全图

慕尼黑先选一个建筑转角，包含相邻两面墙、窗框、路沿和一段遮挡区域。留出一段具有位移的实拍序列用于验收，尽量取得连原始建模也未用过的照片。使用相同的内参和位姿并排查看原片、Gazebo 画面和高斯相机画面；按墙面、道路、植被分别检查误差。镜头横移时检查边线是否稳定、能否看见正确的遮挡关系和背面。用独立测量点检查深度与尺度，另测碰撞面的位置。记录相机输出分辨率、显存峰值和帧时间第 95 百分位，单独列出丢帧。确认建筑转角后，才把同样的采集和制作方法扩到同一张地图的其他区块。

不同地图按证据选路线。赫尔辛基现有网格可先查原始层级和纹理密度。UIUC 和代尔夫特应先查地面侧视覆盖，俯视影像适合道路及屋顶。海宁的原生高斯文件记录了从建筑轮廓、估计形体和实拍纹理取样的制作方式，当前全景可供挑选相邻独立拍摄点；缺少视差的背面仍需补采。

### 已重建的外观对照样区

慕尼黑的高斯相机另做了三米横移对照。将实拍墙面的 443 万个表面高斯叠在原有测绘高斯上，同一条路径在 Gazebo 读回五个不同的机位。第一个机位与标定留出照片重合。在相机 1280 × 720 输出的有效区域内，PSNR 从 16.77 升至 17.19 dB，灰度 SSIM 从 0.346 升至 0.376；对应原片中心立面的 SSIM 从 0.377 升至 0.424。单独使用新表面时此处 SSIM 为 0.294，因此保留叠加方式做后续实验。墙面线条有所恢复，接缝和模糊仍可见。相机动图及与原片的并排裁切位于 `TestRuns/scenes/photos/tum-downtown/facade-review/consensus/layered-gaussian/`；该次检查没有驱动飞行器。

- **慕尼黑大礼堂**。用 10 张标定原片对照同一墙面，依据多机位可见性和颜色一致性为 19,397 个近垂直三角面重贴纹理。开发样区可直接打开 `Build/PhotoScenes/tum-downtown/photo-texture/scene/world.sdf`。在 26 张没有参与本次选纹理的照片上做了对照。一个侧视机位的 1920 × 1080 中央裁切由原图集的 16.79 升至 19.35 dB，俯视机位保持 13.49 dB。侧视图中横向遮阳板的边线可辨，部分接缝仍可见。另在 Gazebo 实测了两个机位；开发样区沿用原碰撞网格。逐张指标、原片对照和原生相机结果在 `TestRuns/scenes/photos/tum-downtown/facade-review/consensus/`。这些数字只衡量本轮外观修订，发布方的原始几何可能使用过评测照片。[TUM 航拍原片](https://tum2t.win/datasets/im-uas)
- **ETH3D Facade**。76 个标定机位拍摄了这处建筑群。使用 66 张去畸变照片训练外观，留出 10 张比较。基础高斯模型在 `Build/PhotoScenes/eth3d-facade/scene.ply`，坐标由同目录的 `scene.json` 归一化。三次实地扫描与相机标定共用测量坐标。用 PyMeshLab 从扫描重建立面和碰撞网格，用照片给网格赋色。可打开 `scene/world.sdf` 查看；`surface/scene.ply` 是在实测表面采样的另一层高斯，使用米制坐标。仓库中的 `tools/photos/build-laser.py` 支持用 `--display-cell 0` 保留细网格供采样，交互查看时使用较轻的网格。`tools/photos/sample-photos.py` 读取原始尺寸照片。原片与三份扫描受 CC BY-NC-SA 4.0 约束，本样区用于本地研究。[数据](https://www.eth3d.net/datasets) · [标定说明](https://www.eth3d.net/documentation) · [许可证](https://www.eth3d.net/)
- **ETH3D 相机与物理证据**。同一 Gazebo 相机沿约 7.06 米的路径实测 13 个机位，网格与高斯结果在 `TestRuns/scenes/photos/eth3d-facade/gazebo/motion/comparison.webp`。高斯画面由实时读回的 Gazebo 位姿生成，并经独立的图像话题收回校验。碰撞试块从 3 米高处落下，最终底面与这一点预期地面的高度差约 4 毫米。这个数值只描述该次物理测试。10 个预留机位在四分之一宽高上，纯照片高斯与加入实测表面后的平均 PSNR 为 19.73、19.83 dB，灰度 SSIM 为 0.625、0.629。原尺寸中央 1024 × 1024 裁切的 PSNR 为 17.23、17.50 dB，SSIM 为 0.628、0.622。测试机位参与发布方相机标定，这组对照用于开发选型。树冠、反光窗和缺少邻近照片的侧面仍有缺损。
- **Horizon-GS Road**。本地原始包含 1,545 张空中照片和 973 张街面照片。选取一段实景上重叠的 96 张街面图，使用 84 张训练和 12 张对照；`Build/PhotoScenes/horizon-road/scene.ply` 是 379,099 个高斯的街区样段。全尺寸留出图平均 19.75 dB。这个阶段只评估街面外观，空地衔接、米制碰撞和发布授权尚待验证。[原始数据与研究](https://city-super.github.io/horizon-gs/)

需要同时具备上千机位和较高单帧分辨率时，候选包括 Mega-NeRF 的 Mill 19 Building，作者列出 1,940 张 4608 × 3456 的实拍照片。本轮未构建该场景，选区前需核对飞行高度下的墙面覆盖以及使用许可。[作者论文](https://meganerf.cmusatyalab.org/resources/paper.pdf)

## 十张仿真地图从素材到桌面的 100 项工作

**0 · 起点。** 六张赫尔辛基图已在产品资源目录，四张校园图有本地 Gazebo 包。2026-11-16 核对的 24 个组合中，19 个通过基础仿真。修订版慕尼黑和 UIUC 的 X500 Depth 均有到访画面内的模型辨认、返航和着陆证据。代尔夫特本轮画面受树冠遮挡，着陆交接超时；海宁本轮因遥测过期保护降落。逐组结果和录像保存在 `TestRuns/compatibility/campus/`。本机桌面导入与 Gazebo 相机读回记录在 `TestRuns/software/integration/campus-maps/`。公开目录仍为上方六图。下列编号表示工作范围与依赖。

### 开工时确定的目录和 GitHub 呈现

| 读者要做的事 | 入口 | 维护方式 |
|---|---|---|
| 开发或重做一张图 | 产品仓库现有 `tools/`、`tools/simulators/` 及实际消费地图的资源目录 | 延用已有地图标识，如 `tum-downtown`。可复用构建脚本和小型来源清单进 Git。确认归属、引用和权限后，将构建曾经只从本机取得的必需脚本纳入相应源码位置。 |
| 找原始观测或试验 | 工作区 `Caches/maps/` 存可重新取得的输入；`Build/PhotoScenes/` 存画质试验产物 | 无法重新取得的原片和独有测量须在整理前单独辨认并保留。样区按真实范围命名；仅从实验升级为全图时，才进入成品目录。 |
| 打开或导入完整地图 | 工作区 `Build/CityMaps/<地图标识>/` | 原生查看打开 `scene/world.sdf`；软件导入选同层的 `<地图标识>.ddpkg`。两者对应同一次构建。保留模型、贴图与碰撞的相对路径，有实际消费者时才建子目录。 |
| 查画质、飞行或桌面验收 | 工作区 `TestRuns/scenes/`、`TestRuns/compatibility/`、`TestRuns/software/` | 证据关联地图标识、资产摘要和软件版本。原始录帧和日志留在相应分类；只有获准公开的代表性画面进入公开说明。 |
| 更新已安装的软件及地图 | 官网、软件内用户主动触发的下载入口、安装器或 Runtime 管理器 | 用正式发布包安装到用户所选目录，开发机的工作区路径不作为依赖。 |

海宁成品目录包含软件导入包、可直接打开的 `scene/` 和可独立解压的 `gazebo.zip`。本地脚本在产品源码 tools/haining/，重建过程文件在 Build/PhotoScenes/haining/，原始素材在 Caches/maps/campus/haining/，核对图和迁移清单在 TestRuns/scenes/photos/haining-campus/。原始观测保留。确认可丢弃的文件统一归入 Trash/ 供人工处理。

GitHub 首页延用现有彩色品牌标识及 Introduction、Flight Agent、Parameter Tuning 三节。地图公开说明从 Flight Agent 段落链接至本页，按正式发布范围列出地图名、覆盖区域、可用机型、许可署名和对应版本的获取入口。用户打开示例优先使用产品内的地图选择或 Gazebo 原生文件。仓库内使用相对链接，站外下载使用与该版本对应的公开地址，在干净环境打开核验。公开目录以已验收且具备分发许可的成品为准，海宁在授权落实前保留于本地。

GitHub 的 `main` 保留源码、必要资源、构建定义及简明使用说明。新地图的大体积原片、训练缓存和全量测试录像留在开发存储；地图成品沿产品发布渠道交付。若大包需要独立下载，先落实与当前发布契约相容的版本化存储及校验，再填写公开链接。沿用现有四种 workflow、五版更新通道与回滚保留规则。地图数量增加时，继续使用同一仓库结构和发布流程。[发布与保留规则](../../release/desktop/RELEASE_POLICY.md)

### 1–10　确定地图、边界和验收规则

1. 登记 Kumpula Campus、Meilahti Hospital Campus、Kalasatama Waterfront、Vuosaari Harbour、Suomenlinna Sea Fortress、Uutela Coastal Forest 的现有产品包和来源。
2. 登记慕尼黑工大、UIUC 工程校区、代尔夫特大会堂与图书馆、浙大海宁四个开发包，分别核实包版本与现有能力。
3. 在每图平面图上标出交付边界、可访问区域和真实场景名称。海宁按全校园定义，其余图按各自实际覆盖命名。
4. 给每图选定代表性地标和连接它们的公共空间。建筑图看立面和入口，海岸、林地或港区改选相应的真实特征。
5. 针对普通用户任务确定必须能看清什么，以及从哪些高度和方向拍摄可作为对照。
6. 建立十图乘六机型的结果矩阵。单元格记录包和机型版本、实际测试、结论及失败原因。
7. 把加载、画质、物理、自然语言往返和桌面实装分别记账。旧证据指向原来的测试条件。
8. 为每图核对照片、网格、点云、预训练权重和衍生物的使用范围、署名及分发要求。
9. 海宁单列本地交付。公开版若要达到十张，预备一张有明确公开分发依据的不同地图，接受相同验收。
10. 在新一轮训练前固定测试机型配置、相机分辨率、性能和任务判据，保留能复查的原始基线及其最差样例。

### 11–20　取得真正有用的原始资料

11. 按观察高度列出每张图缺少的航拍、倾斜摄影、地面近照和激光测量，优先补用户实际会看到的区域。
12. 核查现有原片的拍摄分辨率、时间、来源和压缩情况，保存原始文件与来源标识。
13. 优先寻找有地面和空中重叠视角、相机标定、尺度参考和可核对许可的数据。
14. 把相机位置画在地图上，核对正面、背面、转角和邻近地面的独立机位覆盖。
15. 为慕尼黑找能与航测对齐的街面照片，优先大礼堂和此前明显拖影的街巷。
16. 为 UIUC 补工程图书馆等低空立面照片，核对照片与既有激光、正射影像的年代和对应建筑。
17. 为代尔夫特补大会堂与图书馆近景和测量参照，查明预训练高斯的朝向、尺度和拍摄范围。
18. 为海宁连接图书馆、钟楼广场、求真湖与商业街、食堂方向的独立机位，再逐区补齐全校园。
19. 给六张旧图的缺损区查最细可用原始层级。对替补场景先取一个有代表性的街区或建筑群，测清覆盖再扩大下载。
20. 在开发缓存中保存有效源资料和剩余缺口，核算全图下载、临时重建及成品占盘量，避免重复下载同一版本。

### 21–30　校准相机，恢复真实尺度

21. 去除完全重复和严重模糊的照片。同一全景点的不同朝向保留共同相机中心。
22. 区分雨雪、昼夜、施工变化和动态遮挡，把同一重建批次的观测对齐到一致的场景状态。
23. 留出整段独立机位作为画质验收集，记录这些照片是否参与过发布方原始建模或标定。
24. 核对焦距、畸变、照片旋转及裁切，使投影对应实际像素。
25. 用 COLMAP 等工具求解相机位姿，检查错配、孤立区域与多视图重投影误差。
26. 找到航拍与街面都拍到的固定建筑特征，把空中和地面数据连成同一个坐标系。
27. 用激光、实测长度或已核实的测绘控制点确定米制比例、朝向和高度基准。
28. 另取未用于配准的尺寸、控制点或断面验证位置和高度，保留误差分布。
29. 在建筑转角、桥面和相邻区块检查衔接，定位漂移来自相机位姿、尺度还是源数据变化。
30. 对尚未配准的区域补资料或缩小可信覆盖。保存每图唯一的米制变换供视觉、碰撞、相机和地点共用。

### 31–40　修复已有地图

31. 用现有模型从固定机位渲染基线，分别保存俯视、平视、横移与转身画面。
32. 与同机位实拍比较，把噪点定位到具体的墙、树、路面或贴图接缝。
33. 检查问题在原网格、相机标定、纹理分配还是高斯渲染中首次出现。
34. 保留可靠的测绘几何和原始纹理映射，按真实照片的可见性选取适合每面墙的纹理。
35. 给关键立面分配足够纹理像素，检查窗框方向、文字可辨度、拉伸与邻墙接缝。
36. 利用独立视角剔除动态车辆和漂浮表面，保留树冠等真实细小结构。
37. 用照片或测量表面约束高斯位置和尺度，优先修复横移时出现的双边和沿墙漂移。
38. 参考同时间段实拍校正曝光和颜色，保持白墙细节、阴影层次与树冠亮度。
39. 对原版和修订版播放相同的镜头路径，分别记录改善、无变化和退化的区域。
40. 只把经留出视角证明有效的修改并入该地图。持续看不清且缺少实拍依据的区域进入补采或重建。

### 41–50　用优质资料重建并扩到全图

41. 用 ETH3D 立面作为开发对照，比较窗框、砖纹与遮挡边缘，记录树木和玻璃上的误差。
42. 在 Horizon 街区验证同一区域从空中下降到街面的连续画质；将范围和许可核实的候选用于公开图选型。
43. 对全图按实际街区或建筑群分块，让相邻块含有可验证的重叠观测。
44. 重建稠密表面或对齐激光扫描，用实测表面为墙面、屋檐及地面提供几何基准。
45. 训练基础 3D 高斯，并在相同机位对照带贴图网格，保留可按原始数据复现的配置。
46. 对低空近景增加高分辨率观测，核实细化后的窗框、路沿和入口是否在不同视角一致。
47. 按实拍处理反光、植被和临时物体的外观；缺少可靠观测的区域标明覆盖局限。
48. 合并区块的几何、色彩和曝光，沿连接道路或岸边连续移动，通过每个区块接缝。
49. 为远近观察准备细节层级，实际推近、拉远时检测跳变和闪烁。
50. 按第 3 项划定的边界完成全图，并检查每块的覆盖。海宁从校门、教学区到湖区、生活区及体育区均在此列。

### 51–60　让 Gazebo 画面和碰撞一致

51. 为每张图生成可直接打开的 scene/world.sdf 及其本地依赖，保留原生地图查看入口。
52. 用相同坐标加载视觉网格、高斯、碰撞网格、相机和地点。
53. 从测量表面生成可运行的碰撞网格，按道路、墙、屋顶、坡面等保留影响物理接触的结构。
54. 用多个落体与水平接触测试核对地面、墙面、屋顶及通道，保留接触位置和误差。
55. 为适用机型接入 Gazebo 的实际机载相机姿态、内参和曝光时间。
56. 将高斯 RGB 发布并回读，逐帧抽查 Gazebo 仿真时间和像素，记录真实渲染来源。
57. 检查工作台预览、保存的原始帧和发给视觉模型的采样帧能按时间互相找到。
58. 核对当前机型的真实深度或其他传感器通路，检查它与视觉表面在遮挡和距离上是否一致。
59. 沿起点、路段、转角、目标、返程录连续画面，复查运动时拖影、漂浮、亮度及暗部。
60. 在目标机器测启动耗时、帧间隔、丢帧、显存、内存与磁盘。出现卡顿时比较分块加载和细节层级的效果。

### 61–70　让地图听得懂地点

61. 按地图官方资料核实建筑、广场、道路、湖岸和其他可辨地物的名称与位置。
62. 补齐中英文和常用别名，例如当地用户会说的“大礼堂”“工程图书馆”。
63. 区分建筑中心、入口、室外观察点和可降落的位置。
64. 将可执行地点绑定到经碰撞核对的室外位置，逐项核查已有地名和可达点之间的差额。
65. 从实际观察位置拍摄地标，验证目标位于机载视野内且具有可辨认的特征。
66. 在地形允许处连通起点、目的地和返程，检查实现是否误把建筑中心或屋顶当成室外目标。
67. 通过正常产品入口读取地图地点、机型与任务上下文，核对地图切换后使用的名称和位置。
68. 用普通中文和英文分别发起任务，覆盖别名、口语省略和明确的返回请求。
69. 在同名或没有该地点的情况下检查澄清行为，防止任务被替换成别的目标。
70. 给每张图留下一条可复现的口语任务和独立对照照片，测试时只向用户入口提供日常说法。

### 71–80　完成六机型逐图仿真

71. 在慕尼黑用 X500 Depth 从“去大礼堂外面看看，完了回来”走完一次，绑定最终资产和运行版本。
72. 复查目标是否进入机载视野、模型实际收到哪些帧、是否从外观辨清地点，以及是否返回原地着陆。
73. 在海宁、UIUC、代尔夫特按同样方式各跑本地口语任务；海宁另核实旧版遥测失效是否已解决。
74. 用 X500 Front LiDAR、X500 Gimbal 和其余三款机型分别运行四张新图，连同 X500 Depth 覆盖 24 种组合。
75. 对六张赫尔辛基图复用可核实的既有证据，在最终地图与运行版本上逐个实跑六款，覆盖另外 36 种组合。
76. 为每次普通任务记录理解、实际起飞、到访、观察、返程和落地结果，区分失败和未尝试。
77. 对失败按传感器缺失、任务理解、仿真遥测、图像质量、机体表现或降落交接定位首个故障。
78. 修复后用同一口语任务、目标和可辨画面复跑，避免用放宽容差掩盖问题。
79. 选取成功组合换一句自然说法和另一个已验证目标复测，检查成绩是否只适用于一条脚本。
80. 只开放有对应收据的组合。若一图没有一款机型通过，该图保留开发状态，补修或用独立候选补位。

### 81–90　装进真实产品

81. 将通过的地图做成完整 .ddpkg，随包保留世界、纹理、高斯、碰撞、地名、版本和必要的署名。
82. 核对包内容与通过验收的内容摘要，检查从一台干净机器加载时的全部资源依赖。
83. 把高斯相机和其依赖装入实际运行组件，核实发布程序不从开发机固定路径取文件。
84. 对照每个发行版的产品能力，验证地图目录、详情和可用组合能正确呈现。
85. 在支持地图选择的工作台检查一页六张，十张时第二页四张，打开和切换的始终是所选地图。
86. 验证官方可发布包和海宁本地研究包的分发边界，检查官网及自动更新清单的实际内容。
87. 通过账户旁下载入口测试用户主动更新、进度、断点恢复与更新失败后的恢复，确保旧版本仍可用。
88. 测试从旧版升级，保留安装路径、用户地图和任务历史，验证已有仿真不被更新打断。
89. 在本机实际桌面安装目录和默认安装配置各验证一次，核对 Runtime、Engine Pack 与地图包的版本兼容。
90. 用安装后的程序和配套 Runtime 复跑代表任务，检查相机、碰撞、返回着陆及产品中的历史回放。

### 91–100　发布、核验和交接

91. 明确本轮可公开的十张地图和各自已通过的组合，保存版本、适用范围与已知局限。
92. 对需要替补的地图完成与原候选相同的重建、仿真和实装验收，再计入公开十张。
93. 把经验证的源码和资源提交到对应 main，记录确切的产品、Core、Runtime 和地图版本。
94. 运行 Check code 与 Release runtime，验证与本次地图相配套的 Runtime 和软件更新契约。
95. 用 Release Software 同版本构建、签名并发布五款软件，保留规定的回滚构建。
96. 通过 Deploy website 发布官网，并逐一核对五个下载入口和五个更新通道指向本次正式产物。
97. 核对四种工作流各保留最新一条，四条均来自 main，且与这次发布记录一致。
98. 在开发者本机通过安装器及 Runtime 管理器更新五款和共享 Runtime，保留用户数据并核实安装收据。
99. 交付原生地图目录、移动相机画面和逐图逐机结果；人工从安装后的界面自由选图、移动相机、发送普通任务。
100. 十张不同且可公开分发的地图都能从正式软件打开，每张至少一款机型能完成普通任务，每个开放组合可追溯到对应版本的成功记录；网站和桌面版本一致且人工验收完成后，登记整项交付。后续地图、机型、传感器或 Runtime 更新时复测受影响的组合。

## Kumpula 交接点复核记录

本节合并原 `kumpula-handoff.md`，保留 2026-10-13 的几何复核结论。它记录当时地图版本的静态检查，不代表当前地图已完成逐点实飞，也不能作为其他机型或版本的开放依据。

42 个几何分块对应 41 条市政建筑记录，另有 10 个独立设施身份。41 条建筑记录均生成了室外交接点，并按当时 X500 Depth 的尺寸检查从起降点出发的三维路线、碰撞和净空。附属建筑 29466、79952 需要沿相邻碰撞体并集的整体外边界选点，单栋边界采样曾遗漏可用空地；复核后的点距本楼约 2.7 米、3.2 米，连接不穿过其他建筑。

原 57 个步行道候选中，29466 与 Limingantie 27 的候选连接穿过其他建筑。生成流程改为按所属建筑边界、来源入口和实际障碍重选，旧候选不再作为行动目标目录。若地图没有可达交接点，应询问其他地点。

Physicum 原点 `(54.629, 35.294, 2)` 和 Exactum 原点 `(-75.122, -43.307, 2)` 位于错误入口侧，门到点的直线穿过自身建筑；修订点分别为 `(22.218, 68.372, 2)` 和 `(-93.680, -24.274, 2)`，关联各自来源入口。Chemicum、Dynamicum 原点有可用入口关联，保持原位。Chemicum 位于共享院落，不能仅因交接点距邻楼更近就判定归属错误，需检查与本楼来源入口的可达关系。

没有来源入口时，只生成几何支持的室外立面交接点，不称为测绘入口。图书馆与同一市政记录内的其他设施独立关联；重复地址保留多栋身份，不能直接默认其中一栋。

当前[校园地图构建器](../../tools/maps/build-kumpula.py)读取已离线生成的[建筑与交接点绑定](../../tools/maps/data/kumpula/bindings.json)。原始依据包括固定哈希的市政建筑、OSM 和赫尔辛基入口资料。运行期读取生成结果，不反复解析或增加飞行循环检查；该次复核没有改变参考飞行路线、世界碰撞几何、传感器或控制参数。

历史证据记录的位置为 `Q:/DroneDream-Workspace/TestRuns/Natural-Language-E2E-20261013`，文件名包括 `handoff-geographic-audit.json`、`existing-facility-relations.json`、`handoff-index-qualified.json` 及逐点路线检查。此处保留原记录，不宣称旧路径今天仍存在；新点的桌面实飞证据需单独核对。
