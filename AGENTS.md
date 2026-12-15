- 433/fa3348f 设备构建失败，无IPA：新滑条桥接的 Dictionary::from_iter 使用字符串字面量.into()，真实 plist 1.10.5 的泛型键无法推断（E0283）；日志 D:/OldNewiOS/outputs/OldNewiOS-fa3348f-build-logs/build-iphoneos.log。本地 BTreeMap 替身误掩盖约束，已改为明确的 &str 键，完整辅助模块改用真实 plist 1.10.5 后普通/iOS cfg 类型检查通过；仍不代表设备UI通过。其余本批完整准备模块解析、116条消息/2类宏、critical callback=0及5项Blocks检查通过，均为局部证据。
- 最新用户架构约束：兼容层用于把旧API/ABI适配到现代框架，不允许据新框架自写另一套UI。必须通用，不按应用/版本建立特例。保留原应用资源、布局、子类getter/几何、设置顺序与动画委托；现代默认样式不等于旧版皮肤，私有缺口不能用近似UI冒充。已写入上级AGENTS，后续优先遵守此边界。
- 当前源码按此收紧：UISlider去掉手写颜色/半径/轨道和初始化皮肤，经宿主UIKit真实UISlider测量/绘制（图片cap/空图/nil、tint/状态设置顺序、继承tint、RTL、客体getter覆写及几何覆写），缓存真实快照；没有按Music判断。控件快照尚未真机验证，UIKit27默认外观不会自动成为UIKit9外观。转场去掉统一0.35秒滑动，调用原应用动画委托、真实transitionDuration/animateTransition/completeTransition及取消、帧/键查找；无动画委托不伪造默认动画，系统默认动画宿主桥仍待补。修context键按已有实际NSString常量值读取。CoreImage按旧BlendMode名转发额外宿主滤镜（含linearLight候选），不手写混合公式。UIView.layoutBelowIfNeeded走现有布局桥。不要把本批编译/桥接路径称为原版UI已还原，UILabel._baselineOffsetFromBottom等旧缺口仍保留。
- 2026-12-15 12:06:46Z 已收到29cd26c同提交真机新回传（Core running=true/313帧），快照D:/OldNewiOS/outputs/live-logs/29cd26c-Music-ui-1206Z.txt。用户截图明确大片红色背景、滑条轨道不可见及控件显示仍不对，并质疑是否重写Music UI；本批真机视觉未通过，不能再称“全接好/完整原版UI”。源码未另写MusicNowPlaying页面，原版MusicNowPlayingViewController/ItemViewController及MusicNowPlayingVolumeSlider确实运行；但UIKit控件/默认滑条皮肤/布局与CoreAnimation合成是HLE重实现，“保留原版控制器”不等于“运行原版UIKit”，此前表述须纠正。当前章节明确linearLightBlendMode native blend unavailable，UILabel._baselineOffsetFromBottom缺失；不得把这些未经逐层证明就全部定为红色背景的根因。下一步须按原版语义核对混合、实际控件图片/几何与UI层级，不能只以新增声明/绿色构建当还原成功。
- 432/29cd26c 主账号公开device-only构建成功（run49532319278），iOS27原生源码/现有前置检查与真实设备库编译通过，未跑模拟器。IPA下载校验提交、构建清单、必需导出及SHA256成功；交付D:/OldNewiOS/outputs/OldNewiOS-29cd26c-build/OldNewiOS-29cd26c.ipa，SHA256=37359111432f4ffbbb556bd5622c0c5724e33f4fa87db3a8d6f1c8baaa974695，Xcode27.1/iphoneos27.1。尚无该提交真机画面/操作结果，不能称原版播放页完全修好；沿用v6/歌曲/存档，未清数据，构建期间未继续写功能代码。
- 431/7a677bd 设备构建失败，无IPA：patch_layout_fitting以子串替换原pub mod，生成pub pub(crate) mod ui_layout_placeholders，导致UIKit整个模块无法解析。真实日志D:/OldNewiOS/outputs/OldNewiOS-7a677bd-build-logs/build-iphoneos.log。已改匹配完整pub mod声明；13个实际准备模块通过rustfmt --emit stdout --config skip_children=true解析（不写文件），包括UIKit根模块、视图/控制器、约束、合成器/动画与Blocks。局部辅助类型脚手架未覆盖根声明，不能用此前通过掩盖这个缺口；下一轮仅重新打device包，尚无本批真机验证。
- 2026-12-15 最新用户要求“这批全都接了”：围绕原版 Music 播放页集中补布局测量/约束、播放状态、背景效果、内容动画、呈现与封面数据源。430/a351f25 最新真机自动回传 10:05:41Z 核验提交、Core running=true/1271帧；截图已有真实专辑封面和模糊背景，仍顶部裁切、收起按钮缺失、控件效果与播放刷新异常。不要把 previous.log 的历史死锁当作这次运行结果；也不能称画面通过。
- 本批源码新增宿主 UIKit fitting/约束帧求解（约束弱条目、安装/激活/布局引导、基线/方向、重入及快照生命周期），原版 _dismissButton 确实调用 fitting；保留原版视图和布局回调。补通用 togglePlaybackWithOptions、窗口谓词、实际宿主命令后通知泵；私有 state 核验 rateDidChange/seeklessState 的1暂停2播放，以及 beginSeek 的4正向5反向，与公开播放器枚举分别映射，不猜未核验状态。
- 同批新增真实数据源图片请求/representation、堆 Block 捕获释放及过期尺寸请求隔离，颜色/图片/焦点共享加载链，焦点经本机 CoreImage 人脸检测返回原版 NSValue 归一化 CGRect 数组（无脸 nil）；动态 destination/configuration 生命周期保留。宿主 Quartz 处理原版 colorBurn/colorDodge/plusD/plusL 等实际混合，实时背景采样按 groupName 同帧分组，普通透明度组继续 GPU 合成。效果混合/实时模糊有局部 framebuffer 读回，不能声称全程零拷贝或性能无损。图片内容过渡走实际 dissolve，复制图层保留独立所有权。新增非交互呈现对象/上下文、实际滑入滑出、动画与完成回调；尚未覆盖交互式转场驱动、全部私有模糊预设或非轴向渐变，不称所有 UIKit/CoreAnimation 已完整复刻。
- 本机新辅助文件完整方法体/ios cfg 和35项真实 GLES 签名类型检查通过，实际宏语法441条消息/6类、源码扫描71项必需入口声明齐、critical callback=0；5项旧 Blocks、16项像素数学、7项工具测试通过，均只是局部证据，尚无本批真机UI结果。仍只主账号公开 xcode-27 device-only IPA，禁止模拟器/私有回归，保留v6/歌曲/存档及未跟踪 operations_probe.rs；构建等待不继续写功能代码。
- 429/c7473b7设备编译失败、无IPA：oldnewios_resizable.rs新增MutPtr弱槽却漏显式use crate::mem::MutPtr，真实日志D:/OldNewiOS/outputs/OldNewiOS-c7473b7-build-logs/build-iphoneos.log。方法体stub的根作用域预导入掩盖了真实模块导入，已补源码导入，并把该模块改为使用接近真实父模块的显式导入集合、保留显式MutPtr导入进行本机检查。不能称429有真机验证。
- 2026-12-15 09:10Z：428/60851ff 真机明确闪退，自动回传提交核验成功，仅呈现4帧；快照D:/OldNewiOS/outputs/live-logs/60851ff-Music-crash-0910Z.txt。当前进程主线程在MPUVibrantContentEffectView颜色分析同步等待，MPArtworkColorAnalyzer.alloc未实现导致completion丢失，最终No active threads/deadlocked，不能把补齐封面/模糊源码称为UI通过。日志同时证明radius=60/saturation=1.8真实已执行，不能只取tint单独阶段的radius0误判参数未接通。
- 用户要求围绕整条链集中检查：新增通用MPArtworkColorAnalyzer/Analysis/Mutable结果读取、复制、原版NSCoder键、实际CoreImage CIAreaAverage取样与对比度选色，复制block并核验(analyzer,analysis)双参数；目录颜色回调则只有(analysis)，失败/无图走原版已核验fallback并完成回调。不是复刻Apple私有选色算法。补UIImage.artworkCatalog弱关联与静态目录/分析缓存；修宿主缩略图重复3倍放大，尊重allowImageResizing并保留点尺寸/模糊半径尺度。补通用CAGradientLayer轴向渐变的真实CoreGraphics绘制、颜色/位置/方向/失效与释放；仍不称动画、vibrancy混合和实时Backdrop全齐。新增接收类逐项接口清单audit_artwork_contracts，保留邻近未实现项；16项本地数学测试及完整方法体/ios分支stub编译仅局部证据。继续只打公开xcode-27真机IPA，不跑模拟器/私有回归、不清v6或歌曲、等待不写代码，operations_probe.rs保留。
- 2026-12-15 用户最新要求补专辑封面及原版高斯模糊。443f577 真机截图曲名/播放按钮已出现，封面仍占位，进度/音量不完整，不能称播放页修好。当前批次：内嵌封面同时读 common/iTunes/ID3，metadataVersion=3 在启动前回填既有歌曲、不清数据；MPMediaItem/MPAVItem 接真实静态 MPArtworkCatalog，配置 block 为(destination,image)、图片 completion 为(image)，弱 destination/复制 block 保留重入生命周期。只实现本地静态图片目录，不伪造远程图或颜色分析。
- 同批核验原版 MPUFoundation 的 Now Playing 分类请求 UIKit 样式2010(UltraLight)，随后显式设置 radius=60、saturation=1.8、grayAlpha=0.62、grayLevel=0.97。新增通用背景参数值模型/复制及 UIImage 背景效果入口，通过公开 CoreImage Gaussian、饱和度和 Quartz 叠色处理真实图片，保留原版 MPUEffectCache/页面。仅已核验的2010预设与显式参数，其他私有样式/遮罩/实时取景/完整振动叠色尚未齐，不能称全套Backdrop完成。新增 MPVolumeSlider 的真实 UISlider 子类及公开 MPVolumeView 系统音量桥、主线程与音量事件回读、UIImage RTL标记/镜像；MPAVItem加载/可拖动、AVPlayerItem子类CMTime读回、MPAVController双精度周期回调及取消、16字节SkipLimit。Windows完整方法体stub类型/所有权及iOS cfg分支仅局部编译证据，仍仅公开xcode-27真机打包，禁止模拟器/私有回归；保留v6与存档、operations_probe.rs，构建等待不写代码。
- 426/1488812设备编译失败，未生成IPA：oldnewios_layout.rs:89的数组解构闭包参数缺显式[f32;4]类型（E0282），真实日志D:/OldNewiOS/outputs/OldNewiOS-1488812-build-logs/build-iphoneos.log。13项纯几何/矩阵测试未包含该包装函数；已补类型声明并新增本机完整布局辅助文件的stub消息类型检查，不能称本轮真机UI已通过。
- 2026-12-15 07:10Z：425/9d3eefb真机新报告Core running=true、Presented frames=617，当前章节实际已有MPUTransportButton及有效按钮尺寸；底部previous.log中的c1bc41e旧panic/普通UIButton消息不可算作9d的新故障。用户截图仍无曲名/歌手/完整播放控件，页面仍失败。快照D:/OldNewiOS/outputs/live-logs/9d3eefb-Music-0709Z.txt。当前多个image=true的按钮图片宽度0；通用UIButton布局先缩小图标本身再减imageEdgeInsets，原版MPUTransportButton却按完整bounds计算边距，导致图标被压没。新批将边距用于可用内容区域，再独立排列图像/标题，不按应用判定。
- 同批静态核验_MPUMarqueeContentView.layerClass返回真正CAReplicatorLayer，而宿主无该类；原版MPUMarqueeView.layoutSubviews设置instanceTransform/instanceCount=2。新增通用复制图层类及真实子树重复变换，保留完整4x4矩阵；当前仅实现已核验的count/transform接口，instanceDelay、颜色偏移等仍未实现，不称整套CoreAnimation补齐。13项局部几何/矩阵测试通过，含4项原有矩阵测试；尚无新真机画面验证。只读几何诊断改为优先保留容器/文字、压缩字段并最多96行，旧64行被大量按钮装饰子节点占满，不能继续据未记录的标题层断言标题布局正常。仍仅xcode-27公开device-only构建，等待不写代码，保留v6资源/数据和operations_probe.rs。
- 2026-12-15 06:25Z 已收到同提交c1bc41e的新真机回传，手机Tailscale恢复在线。快照D:/OldNewiOS/outputs/live-logs/c1bc41e-Music-crash-0625Z.txt：明确panic于ca_layer.rs:890的int_width.checked_mul(4).unwrap()，即异常图层宽度造成行字节溢出，不能再说只有旧日志或根因完全未知。新增通用位图bounds/ARM32行宽与总长度验证；CGContext创建失败保留旧有效上下文，禁止保存NULL或提前释放旧上下文。每层首次非法尺寸记录真实delegate类/几何，不按Music跳过执行。
- 同日志明确普通UIButton收到transportButtonEventHandler/setTransportButtonImage等子类消息；原版MPUTransportButton.transportButton调用继承的buttonWithType:，宿主工厂却硬编码UIButton alloc，丢失子类及其初始化/字段。按接收类this分配的通用工厂修复已准备。6项几何数学测试和7项扫描工具测试通过，仅局部证据；异常bounds的完整来源与原版页面效果仍待新真机验证，不把防止panic称为整个Music修好。仅公开xcode-27设备打包，保留v6资源/歌曲/存档及未跟踪operations_probe.rs。
- 2026-12-15：424/c1bc41e已用Xcode27.1成功生成并校验设备IPA，SHA256 5a61642c563f73db60e7e620d2f6c1025e953c77cd67e245cb7d22291141a59a，交付D:/OldNewiOS/outputs/OldNewiOS-c1bc41e-build/OldNewiOS-c1bc41e.ipa。用户随后明确反馈“闪退”，当前仍失败；初次排查手机离线、只有旧日志。后续06:25Z新回传已核验同提交和精确panic（见最新记录）；不要求手动采集日志。
- 423/fabfee2 的前置检查通过，设备Rust编译失败，未产生IPA或新真机结果。真实日志 D:/OldNewiOS/outputs/OldNewiOS-fabfee2-build-logs/build-iphoneos.log 指出SkipLimit缺Debug、静态键参数缺'static；本地stub类型检查未覆盖真实trait与生命周期要求，已同步加强并修正源码，随后只重新派发device-only构建。
- 2026-12-15 最新截图：cb1853a 后播放页仍只有默认封面、灰背景和粗滑条，曲名/歌手/播放按钮缺失，不能称完整UI已恢复。接收服务仍正常，最后自动日志仍f04bcac（02:46Z），手机Tailscale离线；不把旧日志当新版本行为证据。新批按原版静态调用链补通用 UIRectIntegralWithScale 的CGRect隐藏结果返回/像素epsilon与UISlider状态图片和几何；原先前者落入return-0 stub，后者setter丢弃图片。3项数学/7项扫描工具测试通过，仅局部证据。
- 同批静态确认原版MusicRemoteController.copySupportedCommands直接调用缺失的MPRemoteCommandCenter._copySupportedCommands，播放按钮点击也调用该中心的_pushMediaRemoteCommand:withOptions:。新增通用命令注册/弱目标与复制block生命周期、支持/启用状态、33个原版命令getter及真实MR枚举、MediaRemote命令info读取、客体事件与回调分发；不替换原版UI或按应用跳过执行。skipLimit按16字节ARM32结构传递，repeat/shuffle双向枚举已核对原版。98方法体仅完成stub消息的类型/所有权检查与真实宏语法检查，不能称iOS行为通过。仅派发主账号公开xcode-27的device-only构建，不运行模拟器/私有回归；构建等待期间不继续写代码。保留v6资源包、歌曲/存档及未跟踪operations_probe.rs。

- 2026-12-15: 真机 c538b71 仍白屏且点击闪退。已收到同提交新回传，快照 D:/OldNewiOS/outputs/live-logs/c538b71-Music-0010Z.txt，当前及上次均明确 Guest abort_report_np: Unable to find class SSVMutablePlayActivityEvent；不是旧 aa56108 的空函数跳转。静态扫描补按原始字符串匹配依赖的 ObjC class exports，11 框架确实能提前报告该缺类，另有一批可选动态类候选，不称全是启动故障。新批补通用 SSVPlayActivityEvent/Mutable 字段、所有权、不可变/可变复制、原版 NSCoder key 和24字段 protobuf；用 prost 0.13.5，不手写 protobuf 引擎。原版 container 枚举映射 [0,1,2,4,3]、结束原因重排、isEqual 只比较64位 persistentID、hash 取低32位均已静态核对；不按地址改变客体行为。三项 Windows 编码样本/未知字段/枚举测试通过，仅局部证据，尚待Xcode构建和真机。StoreServices 录制服务仍异步返回真实不可用错误，不能假称云端记录成功。
- 同批补 MPAVItem mainTitle/album/durationIfAvailable/type 的真实本地媒体映射；不把 MPAVController 冒充 AVPlayer，不猜私有 state 的状态枚举。白屏未定位完成：加入仅开启远程诊断时、绘制后、每3秒限频且最多16次的只读几何/可见性/绘制状态，不调用客体 getters 或读文字；保留近期几何、JS异常、未识别调用的PC/LR及主动终止标记。NSString格式化/UTF16转换和可选NSBundle路径探测的刷屏降为调试输出。尚无新真机画面通过，不把诊断和协议测试当UI修复。

- 2026-12-14: deda1c0 交付后用户明确真机仍一样，Music 继续未解决。电脑接收正常，但最后回传仍为 aa56108；手机 Tailscale peer 当前离线，禁止把旧日志当新版本回归。新批静态确认 UICollectionView.performBatchUpdates 仅 reloadData，丢弃两个 block；原版 MusicVerticalScrollingContainerViewController 先 _willBeginAnimatedInvalidation 再调用该入口，不能靠补方法名认定执行完整。已准备通用集合更新的实际 block 执行、栈 completion 提升/释放、嵌套/重入及布局就绪后完成；补布局失效上下文的真实对象、路径集合、Flow 标志和偏移/尺寸调整。Flow 默认两个标志由原版初始化置位，尚无新真机行为证据。新增全源码回调参数消费/空 setter/空 initializer 候选检查，6768 方法的基线能在构建前指出 UICollectionView 缺口；修正后 6791 方法、123 个回调命名候选、critical=0。保留 137 个待审查候选，不称已全部修复；helper 传参只是静态消费证据，不等于执行/生命周期/画面正确。9项本地工具测试、145条消息/3类宏通过，仅局部证据。检查已接入原有 IPA 打包前并上传 JSON，无新增测试工作流；只打真机包，不启动模拟器或私有 Actions，不启动子代理。

- 2026-12-14: 用户在交付 4caa4f4 后仍反馈 Music 没变化，必须保留未解决结论。实时接收端 12:14Z 的新报告 BUILD 和运行时均明确为 aa56108，不能当作 4caa4f4 的真机回归；不要要求用户整理日志。仅打真机包，不启动模拟器。下一批依据真实缺失调用和原版 UIKit ARM32 方法核验，补 _UIBackdropView 带 settings 的指定初始化、style 入口、设置保存释放及 autosizing；initWithFrame:settings: 默认 autosizes=false，禁止猜为 true。递归强制刷新按原版先 displayIfNeeded 再对子视图递归。内容容器恢复不等于毛玻璃或完整 Music UI 恢复，仍待真机验证。

- 397/d2845f1的58点只读缓存回归已返回，38点141次。原版采用同步_populateCache路径，缓存取回确有非零对象，不能称异步队列未完成是白屏根因；仍setLayout:nil且页面不完整。新增一批25项通用ObjC运行时接口（23新导出+class_copyIvarList/method_getTypeEncoding语义修正）：Block IMP的完整参数/结构体返回与移除生命周期、原始Ivar列表/活偏移/强弱布局和访问、方法类型/参数、属性元数据。依据Apple objc4源码核对截断type缓冲不保证NUL、强弱ivar所有权。Windows11项既有Blocks/编码逻辑测试、prepare与宏语法通过，仅局部证据；新增iOS27独立libobjc对照与原生集成尚未执行。未证实25接口修复Music白屏，须构建验证。

- 396/5abfa18复用395宿主完成，原版UI仍未通过。只读指令数据在touchhle-host.log（不在常规touchHLE_log.txt），缓存重启命中42/50点、156次；真实文字测量/CGRect返回/布局对象保存均有非零尺寸，例如293.137×31.05，但多个白页文字视图实际setLayout:nil。这排除了这批文字的测量和sret全零猜测，下一批集中观察SKUILayoutCache请求/批次/主线程回调与导航数组构造58点。禁止将观察点数量称为已修接口数量，不重复构建相同IPA。

- 2026-12-14：395/34a76eb全部iOS27原生API检查通过；设备IPA已校验交付，原版首次真实联网正文仍白，保留缓存断网重启虽五标签和7次点击执行，三个正文页仍白、迷你播放器及导航内容缺失，整体UI未通过，Actions最终failure。下一轮仅50个只读原版SDK观察点，复用395已核验宿主，不重复编译或冒充新IPA；同时观察布局请求、文字测量结构返回、尺寸存储/读取、badge数组及导航链。用户要求十几/几十项共用能力集中处理，禁止把观察点数量当成修复接口数量。

# 用户指定的兼容目标和执行约束

- 405/a0c876b复用404宿主，50点观察命中47点178次，宽度345/295的整数转换正确、weak元素表可取回非零嵌套字典，但uniquingMapKey回查为nil，随后setLayout:nil。静态原版IKTextParser复制富文本并委托其hash/isEqualToAttributedString，宿主NSAttributedString却继承地址hash且缺内容相等，NSDictionary复制key后哈希变化，是已定位的直接缓存语义缺口。新批通用补富文本内容hash/isEqual/按有效范围交集比较属性，包含独立Foundation oracle与复制富文本的合成字典键16项场景；仅完成源码准备/宏检查，尚待iOS27原生及原版五页验证，不能提前称Music白屏修复。用户明确前包真机仍一样；暂停无直接因果证据的试探包，保留导航/迷你播放器/页眉和黑块未解决状态。

- 406/f95fe47设备IPA已校验交付（SHA256 96bb98e1dc00caab2cd826ab0efc804f121bd9f5a11aa5bc0d81a527d245846f）；406模拟器仅因新增测试内文档注释拼接位置错误编译失败，407/bdea49c只修测试后原生全部API通过，包括Foundation独立oracle的16项富文本/复制键查询。407原版回查已实际取回非零布局，setLayout非nil，文字视图从0×0恢复294×32和271×20，draw=true且ink=true；但截图为黑条、推荐/新内容仍白、导航/迷你播放器/最近添加缺失，加号黑块仍在，整体UI失败。首次180秒未送达点击、第二次7点击均送达且无fatal，不能据此覆盖用户新增真机点击闪退。用户三张新图明确只有两个标签、播放列表黑块/编辑页错位和点击闪退；自动日志仍45d763a，手机Tailscale peer100.116.198.3离线，电脑100.107.83.72:27891服务正常，不要求用户采日志。
- 下一批通用合成检查：UIView默认opaque=true，而compositor在无background时禁用透明混合，忽略了CGImage/绘图位图的覆盖alpha。仅保留已将alpha置1的opaque GL backing走禁混合，其余图像/位图保留alpha；新增独立UIKit oracle与真实GLES framebuffer六点像素对照。尚待原生验证，不能称黑块已修。CI原始位图捕获扩展到普通drawRect视图，并在原版五页后增加新建播放列表/取消/专辑详情/返回六次点击，构建前先完成准备/宏/解析检查。

- 408/6f69315设备IPA已校验交付（SHA256 7efd2c1f9845f8f0ca165324d0b54be451c4cd790f906dfcd21257e879a88bab），用户明确仍不行。Foundation等filesystem全部API通过；glkit新alpha oracle发现原先把图片和drawRect位图按同一透明规则处理过宽，原生UIImageView opaqueYES保留alpha，但显式opaqueYES的drawRect backing为不透明；断言先停，后续GLKit断言未执行。原版推荐页已实际显示FUSE.Error.YoureOffline未翻译键名（前版空白），其余正文/导航/迷你播放器/黑块/页眉仍失败，不能称UI修好。第二次12/13目标发送无fatal，但330秒实际点了右侧按钮而非Cancel，345秒目标被前景页面拦截，专辑目标缺失，不能称取消/返回通过，更不能覆盖真机点击闪退。
- 409/a9bf5ed只复用408宿主短回放，没有新IPA。新增的dylib原生opacity对照在诊断重定向前运行，报告没保留其输出，不得宣称已获得默认值证据。已将其移到可靠的native API oracle内输出7种默认/显式opaque/clear背景组合，不继续为该探针单独开回归。
- 新直接资源缺口已静态核验：原版JS UpdatableAssets.loadResource调用en-us.json等basename，v6原包有完整翻译JSON；原版StoreServices SSUpdatableAssetManifest.assetWithName先完整名称再lastPathComponent查索引，_setAssets按asset.name建字典，而宿主解析把name保留为完整目录导致查询nil。新批将asset.name设为basename并保留原嵌套cacheURL，补查询full path/basename fallback、真实UTF8内容和missing样本；原版29点观察记录资源加载返回与页眉metrics/UIFont缩放链。合成修正收窄为仅CGImage保留alpha，opaque drawRect/GL保持原契约。CI点击增加标题匹配和真实hit祖先校验，不再把被遮挡目标的坐标发送算正确目标。尚待新iOS27 API与原版页面/取消/详情回归。

- 394/da385fd设备IPA已校验交付（SHA256 f9bfb35c45be2f2e6670a2e228e364904e03cbc4581dc9250b6ebb0fb40b8298）。实际首次network=1取得841项真实配置且legacy_music_tabs=true；保留沙盒第二次network=0，真实恢复缓存，五标签出现、7个目标全部点击且无fatal/JS异常。但推荐/新内容/广播正文仍白、缺迷你播放器、导航内容不完整，不能按execution_receipt_passed=true认定离线UI成功。首次仍白屏且2个本地目标均不可见，不能称首次UI通过。
- 394的Foundation系统Map oracle已通过，后续probe错误地用GuestFunction::call_from_host返回NSMapEnumerator，命中该测试调用入口不支持结构体返回的断言；这不是生产NSEnumerateMapTable导出崩溃。已改用真实C导出call_from_guest和带前后保护字的隐藏结果指针验证。其他未执行API仍待验证。
- 新一批按通用文字/导航布局集中补：加权系统字体和等宽数字字体，保留字体特性到本机TextKit；firstBaselineOffset复用真实测量值；top/bottomLayoutGuide按实际栏在子视图中的坐标给出长度，并保存16字节导航inset调整；导航数组animated setter及nil清空，8个导航对象属性setter先保存新对象再释放旧对象，防自赋值悬空。核对完整UIFont字典键，补5个缺失描述符/特性常量，纠正UIFontWidthTrait为NSCTFontProportionTrait；原有9个浮点字重常量保留，未重复导出。布局引导不等于已经实现全部自动滚动inset/Auto Layout功能。新API与原版截图尚待Xcode27验证，不提前称正文恢复。

- 393/bb1984d已完成并交付IPA（SHA256 1f3c4e9f95917b3b87a38d5183b0c124428509e75dabc8a6cb910673511d31d6）。15个C导出和22个新增/修正ObjC接口声明集中构建；Xcode27实际编译通过，媒体类型正反转换原生检查通过，Map原生oracle在stage11中断：NSMapInsertIfAbsent应返回已有值而不是已有键，后续API未执行，不能全部算失败。两次原版启动存活且无JS异常，歌曲文字可见但仍仅2标签、缺迷你播放器；第二次实际4次点击/3次缺失标签，整体UI失败。
- 393新查明测试脚本导入音频时硬设profile.networkAccess=false且调用networkAccess:false，首次回执曾只记录manifest计划true，实际日志明确network=0；故391至393所谓联网初始化均不能作为联网证据，也不能仅凭无STORE-BAG/CLOUD-SERVICE成功日志推断未调用加载链。已改音频导入后继承测试请求的网络设置，并以真实emulator launch日志校验回执；与Map返回值校正合并为同批重验，不另外拆接口构建。原始五页仍未达到用户参考照片。

- 2026-12-14最新：用户要求按十几/几十项共用接口集中修复，不按单个报错反复构建。392/3f5ec43设备IPA已校验交付，全部iOS27原生API通过，但原版UI仍只有2标签、歌曲文字透明、缺迷你播放器，整体未通过。第二次计划有7个点击，实际因重复读取manifest只执行2个，不能称五页验证；已修此脚本覆盖及滚动补丁误匹配Touch handling properties导致接口被裁掉的回归。
- 本批正在集中补Foundation C MapTable枚举/成员/条件插入/复制/列表，UIKit按客体链接SDK计算禁用文字透明度，ARM32 BOOL低字节参数解码，媒体类型正反转换/查询归属与分组/collection itemsQuery/起播位置和真实默认值，以及URL-bag服务可用性观察触发配置加载。新增构建前核心API表面保留检查，重新静态核对11个原版框架；仍需Xcode27实际编译、API对照与原版五页截图，不能提前称完整页面恢复。保留未跟踪operations_probe.rs，不启动私有Actions或子代理。

- 批量工具新增同一ObjC类中的重复方法检查，已合并UIViewController几何KVC与普通view连接，移除NSProcessInfo过时版本字符串覆盖；准备后的生产代码无重复ObjC方法。本地通过934条消息/12个类宏的真实语法匹配及纯解释器约束检查，只算源码证据。完整静态清单D:/OldNewiOS/outputs/music-ui-batch-audit/contracts-after.json及.md仍保留惯性减速/滚动动画通知对应的未完成能力；不得假造结束回调或称所有候选都已实现。

- 2026-12-14用户要求与五张真实iOS9离线Music照片逐页对齐，并要求批量定位/修复，不能继续按一个报错反复打包。391/1a891f3设备IPA已下载校验交付（SHA256 13a9f1ee205a0fdae3e73f7f1033a7314598d3cb18728384c83bf5642713c81f）。全部iOS27原生API通过，包括trait继承/通知、独立NSSet复制和订阅服务能力缓存；原版两次截图仍仅2标签、卡片/正文不完整，分类原生操作未成功，整体回归失败。主机HTTPS断开导致下载监视退出不等于Actions构建失败；391实际设备成功，原生应用验收失败。
- 新批静态扫描覆盖实际加载的11个原版框架，扩展检查“原版实现了delegate，但宿主从不发送”的行为边。基线D:/OldNewiOS/outputs/music-ui-batch-audit/contracts-before.json发现9项选择/滚动/显示回调候选；另已静态证实原版table willDisplayCell负责绑定实体数据，而宿主只创建cell没有发送该回调。集中补表格显示/结束、复用及回调触发reload的递延，表格/集合触摸选择及状态，拖动开始/结束/目标偏移，UIControl hitRect，显式画布与UIScreen坐标一致。按真实匿名配置实现SSURLBag持久缓存/上下文隔离/失效，补原版MP_capabilities的u64 ABI（未知状态仍0，不伪造权限）。新增原生测试及原版“首次联网初始化后，保留沙盒断网重启并点击五页”的合并回归，尚未运行，不得称完整UI已恢复。原始资源包仍v6，用户数据不清除。

- 2026-12-14用户提供五张真实iOS9 Music离线照片：离线保留我的音乐/播放列表/为你推荐/新内容/广播、顶部头像搜索、最近添加/分类列表及迷你播放器；在线页显示原版离线提示，不是正文白屏。当前45d763a用户确认仍表现一样。公开390/cdf56be全部iOS27原生API通过，两次原版启动无fatal且找到歌曲行并发送普通点击，但截图仍专辑卡片过小、正文空白、只有两个标签，不能称UI修复或点歌成功。新静态证据：原版traitCollectionDidChange:更新FlowLayout尺寸和文字描述，而兼容层从未发送该通知；NSSet mutableCopy缺失，私有mutable set的copy/mutableCopy还错误共享可变对象。按通用trait继承/通知/命名值与独立集合快照修复，待新原生验证。原版MPCloudServiceStatusController从真实URL bag的musicSubscription键存在性记录服务可用，不能等同账号已订阅；断网保留真实已缓存能力，禁止假造账户、订阅或强塞标签。
- 387/389新增几何测试曾编译失败，388取消；390已编译并通过几何KVC/KVO与父容器通知的实际iOS27原生对照。生产代码与已交付45d763a相同，未重复构建设备IPA；原版截图失败优先于绿色接口回执。继续保留未跟踪scripts/native-probes/operations_probe.rs。

- 386/dd8eff4设备IPA已校验交付D:/OldNewiOS/outputs/OldNewiOS-dd8eff4-build/OldNewiOS-dd8eff4.ipa（SHA256 38da981a2ce9a1a3ef504b5ea3e5ceab80e6d1db7db0fff11a90569296b4001c）。全部iOS27原生API通过，含实际Foundation 0x102/0x502整数/指针键对照；原版两次回归无fatal，确实点击分类并通过原生可访问性选择“歌曲”，但目标歌曲行不可见，故应用回归不通过。截图仍错位且列表空白，不能称可用。
- 用户“还是闪退”后的首批回传仍为57a21b8旧进程0x502退出，随后新回传已确认dd8eff4正在运行，用户新截图分类为“歌曲”而列表空白。当前是列表容器/布局未恢复，不能把previous.log旧崩溃算作dd8的新崩溃，也不能据此说用户操作有误。
- 新批按通用容器契约补contentScrollView/viewIfLoaded、保存preferredContentSize及父容器通知、UIView/UIScrollView/UIViewController几何属性的KVC装箱/解箱与尺寸/偏移/inset的KVO通知；原首选尺寸setter是空实现，原滚动setter不发观察通知。已通过准备脚本、Rust解析和类宏语法检查；新iOS27原生对照及原版回归尚待执行，不能提前称列表已显示。

- 最新57a21b8真机反馈为闪退，自动日志确认同提交仅呈现2帧，panic位置ns_map_table.rs:207：Unsupported NSMapTable personality 0x502；图像缓存已进入此前未覆盖的整数键/不托管内存模式。须按通用NSPointerFunctionsIntegerPersonality/NSPointerFunctionsOpaquePersonality比较及已有独立内存所有权修复，不能退回空属性或跳过缓存执行。设备IPA已交付D:/OldNewiOS/outputs/OldNewiOS-57a21b8-build/OldNewiOS-57a21b8.ipa（SHA256 ae4012348c823e85b028c95ae427c3500a44467ef67f7de434dc6c8558ad30a4），不能称可用。
- 384/57a21b8仅模拟器的CI点击驱动因serde_json未依赖而编译失败，设备构建成功。385/1d51adb改用现有plist解析后，全部iOS27原生API通过（包括新菜单/集合/FlowLayout自动失效），但原版观察在启动前因Python局部import遮蔽全局plistlib而失败，没有原版新截图或点击结果。已删除该局部import；若只改测试脚本可复用385编译宿主，但新NSMapTable运行时修复需要新构建，不得复用旧宿主冒充修复结果。

- 383/de86c6c设备IPA已下载校验交付（SHA256 ed7be36c9c89999b9e94c7aa9148070a3cecd0bcdf2347fc911c17d659138c61），游戏设置里的本地音乐入口已移除，只留全局；全部iOS27原生API及生产导入/客体播放器检查通过。原版首次/重启仍仅显示排版错误的专辑卡片和分类按钮，不能称已可用。用户真机同提交确认“点不了、页面不对”；自动日志确认为1首歌曲且文件存在，分类按钮有UIControl回调，但没有正常弹出分类菜单。静态原版调用链证实依赖未实现的UIAlertAction descriptiveText工厂；继续补此通用创建接口、媒体批量属性/分组、NSSet集合操作及FlowLayout度量自动失效（原setter只存值不重排）。新批等待原生验证，不能用383的截图当新结果。

- 2026-12-13最新真机反馈：b5e6e98导入后原版Music仍没有歌曲，不得标记为修复。用户指出其他游戏设置也出现本地音乐入口；统一仅保留全局“设置 → 本地音乐”，资料库使用全局开关，不再保留单应用开关或快捷禁网按钮。继续按通用MPMediaLibrary资料库判空、MPMediaQuery复制/批量过滤/计数接口排查，并通过自动日志记录资料库数量和来源（不包含歌曲文本），不得要求用户重新导入或清除数据。
- 公开381/b5e6e98的全部iOS27原生API检查通过，生产Swift导入及客体MPAVController实际播放时间前进也通过，但原版Music首次及保留沙盒重启均显示空库；日志明确缺少_hasItems、_hasCollections、collectionSectionInfo和predicateForProperty，不能用接口通过认定原版显示歌曲。新批集中补查询存在性/复制/过滤/计数及分区信息，并移除单应用音乐设置；待新原生回归。Windows完整类型检查因未安装dlltool未完成，不能冒充已通过，Rust解析检查仅为源码证据。
- 382/bab757b的模拟器与设备均因objc_classes宏内类方法出现在实例方法之后而编译失败，无新IPA或应用结果。已修正排列，并用同一宏匹配语法通过Windows源码检查；需新xcode-27构建与原版回归，不得把382标记为通过。

- 2026-12-13最新转向：用户明确“可以把歌曲导入进去吗”“只听本地音乐了”，当前优先音频导入、共享本地资料库和本机播放；不再继续在线Music页面回归。379/6f61ec5设备IPA已校验交付但不含本地导入；未完成的在线任务49103404161已取消并强制终止，不能称该轮API通过。保留原版UI目标，通过通用MediaPlayer/MPAVController及只读媒体URL桥接本地歌曲，导入页提供试听；不把新导入功能说成已经在真机验证。新增音频源码和iOS27原生测试仍待合并验证，原始歌曲与客体存档均保留。

- 唯一应用兼容目标为 iOS 27。禁止使用 Linux、Ubuntu、WSL 构建、运行或回归测试本项目，包括把 Linux 应用回放当作兼容性证据。
- 所有 GitHub Actions 检查、构建、打包任务必须使用 `runs-on: xcode-27`，不得引入 Ubuntu/Linux runner、容器或替代回放。
- 应用功能、画面、输入、场景切换和稳定性以 iOS 27 原生宿主、iOS 27 模拟器及用户真机为准。同一提交的 Windows/macOS 离线 CPU/ABI 检查只证明局部语义。
- 禁用 JIT 和客体 AOT，不越狱，不启动旧版系统。优先使用现代 iOS 的同类系统能力，必要时做通用兼容桥接。
- 修复应覆盖通用 API、ABI 和完整指令族，覆盖合法位宽、ARM/Thumb 编码、寄存器重叠等；禁止按游戏 PC、游戏名字或版本跳过执行/伪造成功。
- 修改 `runtime/` 覆盖层与 `scripts/`；不要直接修改固定的 `engine` 子模块或把 `build/runtime` 的临时修改当作源代码。
- 新 IPA 完成并校验后立即交付，其他验证继续。不能因自身某个回放未通过而扣住测试包，也不能以旧包替代新包。
- 用户已确认 Angry Birds 1.0 发射与双指缩放可用，不要反复把相反的离线现象当真机故障。
- 用户不采集日志；自行复现、采集诊断。不要启动子代理。
- 已交付 34b7ee0 的 Angry Birds 5.1.0 真机仍闪退，不能标成可用；Fruit Ninja 闪退未修；Jetpack Joyride 的 THE STASH 进入/返回与星星渲染需继续验证。

- 最新补充：用户确认水果忍者在 9880215 仍停在 Loading，不能称已修复。新一批 8 个原始 IPA（Doodle Jump、Office Mobile、Chrome 25/47、Apple Store、Fruit Ninja Free、Subway Surf、Temple Run 2）也必须保留为通用能力与原生回归目标。

- 2026-12-09 最新真机反馈：Angry Birds 5.1.0 在重装整个 OldNewiOS 后可以运行；旧包闪退保留为历史，不再把所有真机启动都判失败。重装同时清存档和宿主设置，根因未定，安装提交与关卡稳定性未确认。不得自动清除用户数据。

- 2026-12-09 最新真机反馈：Angry Birds 5.1.0 能运行但有遮罩阻挡；神庙逃亡 2 已能运行但没有重力感应。用户要求原版愤怒的小鸟各主版本回归，补最低 iOS6/7 样本；按真实 bundle ID/架构/MinimumOSVersion 核验，不把 Seasons 或 Angry Birds 2 冒充原版。遮罩、长启动黑屏与通用传感器仍需验证。

- 2026-12-09 存储要求：后续下载、构建包与输出使用 D:/OldNewiOS/outputs；已按用户要求永久删除之前41个 OldNewiOS 构建IPA，不进回收站。原始游戏IPA保留。神庙逃亡2新增真机故障：点击 MENU 黑屏，未修复。

- 2026-12-09 单游戏设置已交付：99ca057；用户确认前摄左右标反后，dd0d146 交换了界面选项对应值。最新 7c28022 包含该文案修正及通用 RGB555/位图字节序修复；不要把字节序缺口直接当成 Doodle Jump 平台消失的已证实根因。
- 最新 Doodle Jump 真机反馈：兼容合成下 Play 有响应但跳跃平台不可见；直接呈现下画面冻结但操作仍有响应，尚未确认修复。自动回放须处理首次“是否上传分数”弹窗，然后正常点击 Play；只看启动页或进程存活不算进过游戏。

- 2026-12-09 后续真机结论：d65d16d 的兼容合成已恢复 Doodle Jump 平台，原生 1.23/1.28/2.9/3.8 也均有平台。用户确认疯狂喷气机当前没有问题，旧 STASH/返回/星星故障保留为历史。地铁跑酷需多版本共用兼容实现，原 1.59.1 的 Unity PlayerSettings 失败仍待解决。新增 Doodle Jump Free2.4（最低 iOS6.0，SDK9.2）用户原包；最新反馈为直接呈现点击 Play 后画面卡住，兼容合成正常，不能继续笼统记为所有按钮不响应。

- 2026-12-09 最新真机结论：efc98b7 的直接呈现已能进入旧版 Doodle Jump，用户反馈画面卡顿，明确指旧版而非 Free2.4。性能优化必须按通用 ES1 呈现路径实现；Free2.4 的原生回放仍停菜单，保留独立输入/覆盖层问题。

- 2026-12-09 最新范围：旧 Doodle Jump 直接呈现画面仍卡；神庙逃亡2点击 MENU 黑屏未解决；地铁跑酷必须与这两项一起继续，不能三选二。旧水果忍者和疯狂喷气机用户已确认可运行，新 Fruit Ninja Free 仍有出声即闪退反馈。以上最新结论优先于历史失败记录。

- 最新补充：Doodle Jump 卡顿明确发生在点击 Play 进入游戏后，菜单画面不算验证。HD 应用横屏前摄左右选项下画面方向反、触控不反；修呈现变换，勿全局对调触控。神庙逃亡2黑屏仍未解决，新增神庙逃亡1作对照（用户反馈黑背景且中央Play点不了），自行找完整原包并验证；不能未经核验断言两者引擎相同。

- 最新真机反馈：旧 Doodle Jump 卡顿已解决，Game Over 输入文字不可见仍需查；神庙2 MENU仍黑；神庙1.6.1滑动同时误判点击且Play无效；新版Fruit Ninja和Subway仍失败，四项持续一起推进。

- 2026-12-10 最新真机反馈：8a7594e 后地铁跑酷仍失败，新 Fruit Ninja Free 进度条后闪退，神庙逃亡2仍失败；Bad Piggies1.6.0必须重新纳入本轮。原生220仅证实新水果到提示窗、Subway1.41到菜单、神庙1进入教程；Subway1.59.1仍PlayerSettings退出，神庙2 MENU仍黑，不能用进程存活替代场景通过。

- 2026-12-10 最新范围更新：用户确认无尽之刃已经可以运行，停止新增其测试。当前批次保留 Story Mode（真机1.1，原包1.4另作对照）、Subway1.41/1.59、新 Fruit Ninja Free2.3.2.4 和 Bad Piggies1.6.0；用户再次明确要求查看 Bad Piggies。dfc60b4 真机 Bad Piggies 最新记录为呈现2帧后停滞，仍有 Mono 泛型方法查找异常；不能把历史闪退覆盖成当前每次必闪退，也不能标为修复。

- 2026-12-10 后续：用户真机 c5d741a 的新 Fruit Ninja 仍闪退、间歇卡顿且多点触控不正常；动效卡顿也须通用排查。多点链路不得写死2/5/10个触点上限，应传递宿主实际交付的全部触点，保留应用的 UIView 接收语义；模拟注入触点数不能冒充硬件最大触点验证。Minecraft PE各版本必须继续，0.12.3/0.14.0 的最新原生回放有C++异常后abort，不能称已通过。c5真机水果日志显示 openURL("ShowAd") 触发错误的客体退出并在清理时崩溃；尚待后续通用URL修复验证。

- 2026-12-12 最新 Music 真机结果：25516f2 在蜂窝联网后仍整屏白屏，用户再次确认，不能标为修复。该批通用 CFRunLoopSource 回调/生命周期和蜂窝网络分类已通过 iOS27 原生 API 检查；真实原版线程现已到 _startWithScript:scriptUrl:，但 JSContext alloc、JSValue、JSManagedValue 未实现，evaluateScript:withSourceURL: 接收 nil。下一步需要通用 JavaScriptCore/JSExport 对象、ABI 和回调桥接；不能以 JS 空实现或本地页面截图当作在线 UI 成功。原生截图仅显示本地空库和播放列表，未复现整屏蜂窝白屏，也无有效广播页截图。

- 2026-12-12 后续 Music 真机结果：4f1d43a 仍白屏，自动日志确认安装提交。原版约 1.1 MB 的 index.js 已在宿主 JavaScriptCore 执行并输出 Music init:1603.4.2；真机及原生350均因 NSHTTPCookie alloc 未实现而报 failed to create cookie，随后 MusicApplicationController 初始化失败。新增通用 Cookie/宿主共享网络存储、JS Class 对象转换及 VM 清理修复待原生验证。API350测试的 roundtrip:value: 用例名称错误已修成 roundtripValue，后续检查尚不能算通过。资源包仍用v6，不要以HTTP200、本地空库截图或进程存活认定原版在线UI恢复。

- 最新：cc47040 真机仍白屏，但当前日志的 Cookie 创建异常已消失；不要误读 previous.log 的旧异常。原生354的 JSC 回归在 currentThis.toObject 返回 nil 处失败；原版 Music 读取 App 后同样没有进入 onLaunch。根因线索已落实为 objectWire 将 guest ID 以 NSNumber<double> 编码，Rust 仅接受整数 token 导致ID=0。修复使用整数装箱，须重跑原生回归。Cookie测试先前被JSC断言挡住，尚未执行；已调整顺序。SSVCookieStorage/订阅状态仍有缺失日志，但未证明它们是当前停点，勿盲目扩展或伪造订阅。

- 最新真机8b20a13仍白屏，自动日志确认提交；原生355证实对象身份修复已让原版进入onLaunch及TabBar的onSelect/onNeedsContent。新的原版异常为DOMParser之后documentElement返回空，导致undefined.childNodes；现有libxml2只返回不透明编号，原版直接读取ARM32节点字段，缺少可读结构ABI。新增通用树结构桥接及环境内句柄表、节点回调，103个树相关入口包装器已通过Windows离线类型检查（仅局部逻辑证据），待iOS27原生回归。原生355的Cookie测试在拒收策略下显式setCookie的预期错误，宿主实际允许显式插入，新增policy读回检查并修正断言；其后JSC检查尚未执行。资源包仍v6。

- 原生356/8e1c3be：全部GLKit及filesystem接口检查通过，包括Cookie、XML树ARM32结构/私有字段/变更/销毁回调、JavaScriptCore ObjC/C API/嵌套调用/共享VM。原版Music已能解析模板、读取documentElement和childNodes，但广播截图仍为空，新异常undefined.ownerDocument。静态/动态证据显示DOM查找直接读取XPath结果/节点集结构，原桥接仍为opaque handles；同时adoptNode调用缺失的xmlSetTreeDoc。下一批补XPath上下文doc/node同步、结果四种值/节点集/命名空间生命周期、xmlSetTreeDoc/xmlSetListDoc及真实解析错误回调；离线类型检查仅局部证据，待iOS27原生验证。最新已交付IPA为8e1c3be，不能称Music页面已恢复。

- 原生357/eb66f96：全部接口回归再次通过，含XPath四种结果/命名空间生命周期、直接上下文节点写入、跨文档归属和错误回调。原版Music已越过ownerDocument异常，执行insertBefore/adoptNode并调用pushDocument；随后宿主SIGBUS退出。实际ips主线程PC位于xmlFree数据符号(__DATA)，上一帧xmlNodeGetContent，证实原包装器把libxml的allocator函数指针变量误声明为extern函数。下一批通过C shim修正原生free/malloc/atomic/realloc/strdup，客体五个符号改为环境内共享的函数指针变量，新增真实内容/属性读取及序列化往返回归，待iOS27原生验证。最新已交付eb66f96，页面仍未确认恢复。

- 原生359/c26555b：Cookie、JSC、XML树/XPath/allocator及内容往返的全部原生API回归通过；xmlFree数据调用SIGBUS已越过。原版Music完成pushDocument并创建StoreKitUI文档/collection及文字布局线程，但dlsym(MPMediaItemPropertyIsLocal)返回NULL，原版随后读取该数据变量触发MemoryError，不能称在线UI恢复。下一批按iOS9参考系统核对完整216个MediaPlayer实体/歌曲/播放列表属性常量，桥接宿主属性别名和isLocal/云端筛选，同时补日志证实的NSArray谓词查找及富文本块枚举；尚待原生验证。字体描述符私有入口、NSStringDrawingContext及NSShadow仍有真实缺口，不得将其误称为本次已证实崩溃根因。已交付ed55d8c设备包；c26555b仅修测试代码类型。

- 原生363/7740bbb：新增216个媒体属性数据导出/宿主别名与isLocal映射、NSArray谓词查找、富文本块枚举已通过全部iOS27原生API检查；7740bbb只修测试代码，生产代码与已交付fa82ca6相同。原版180秒回放无fatal、之前IsLocal空指针已越过，但仅取得30秒和180秒本地页面截图；广播页105秒截图超时，视图树仍为ActivityIndicator占位，不能称在线UI修复。用户确认fa82ca6真机仍白屏，自动日志证实当前线上缓存执行Music init:1710.5.1，原生首次执行1603.4.2、随后下载140个1710.5.1资源；下一步须加入保留缓存后的重新启动回归，并核验在线页文字布局/字体/collection缺口，不得清用户数据或锁死应用版本绕过执行。资源包仍v6。
- 2026-12-12电脑重启后按用户要求恢复Tailscale日志接收服务：D:/OldNewiOS/tools/log-receiver/collector.py后台监听100.107.83.72:27891，已实际收到iOS27.2.1真机新日志。WinUI启动未就绪，当前运行的是后台collector；不要把它说成WinUI窗口已恢复，也未添加开机启动。用户要求取得回归使用的Music包：D:/OldNewiOS/outputs/music-ios9/Music iOS 9.ipa，143051字节，SHA256=26915c4efc0ac6eccbfcf46eaa665f9626299a4885a6596495ca2ccbab8c9f78，com.apple.Music，MinimumOSVersion9.3，CFBundleShortVersionString2.0，已核验并交付链接，必须搭配v6资源包；这份原始包也不能称在线页验证通过。

- 原生364/f3bd797复用363宿主，新增通用保留沙盒的第二次启动回归：首次1603.4.2与重启后的1710.5.1均稳定停在广播白色占位页，全部截图已取得；第二次启动前缓存索引确实存在，未改变运行兼容代码。用户收到完全相同原始Music包后再次确认真机仍白屏，不能再归咎包版本或脚本缓存差异。当前新增通用UIKit子控制器所有权、手动appearance嵌套/转发和窗口/导航/弹窗统一通知链，替换原本空实现；新增真正宿主UIKit顺序对照，尚待原生API及原版回归。unset title从类名纠正为nil；移除画面中的DocumentContainerViewCont不代表在线内容恢复。字体、NSStringDrawingContext、NSShadow和imp_implementationWithBlock仍有缺口；尚未证明它们全部与当前白屏因果相关。

- 原生365/fc6fd3b：设备IPA已下载校验并交付（SHA256=6ec9d2a5ea0cc6913d01328a3633b3929268b9fa35a077a9384c9e2d8cac7733）。GLKit通过；filesystem在新增appearance原生顺序对照处失败，当前实现子控制器did在父控制器之前，宿主为父did先、子did后；后续部分API未执行，不能称其他子系统回归失败。已在工作代码校正并改为完整顺序对照。原版首次及缓存重启都已实际进入SKUIDocumentContainerViewController/Stack/Sections的appearance，仍白屏，生命周期缺口未解决在线加载。
- 新直接停点：364与365两次启动日志均有[JAVASCRIPT-EXCEPTION] system.environment ITML delegate 'cookieOwnerObject' object not found，之前大小写检索漏掉，不得继续只搜“JavaScript exception”。紧前为SSVCookieStorage.sharedStorage未实现，JS依据typeof itms.cookie选择Cookie对象，而兼容层将所有ObjC nil对象返回编码为undefined。下一批补通用SSVCookieStorage共享匿名HTTP jar/显式用户隔离/苹果响应Cookie头，以及JSC显式nil对象和JSExport空返回分别采用宿主原生转换（缓存一次，不按app返回特值）；新增原生Cookie隔离和JSC两种nil语义对照。Music回归现要求无[JAVASCRIPT-EXCEPTION]，进程/帧循环存活不能放行。当前仍未验证修复。

- 2026-12-13：原生366因新增测试代码对原始id使用dot属性导致编译失败，已取消，无可交付IPA；1971832修正测试转换及取全部Cookie时缺省URL语义。公开367（48997839198）设备包已成功，下载校验并交付D:/OldNewiOS/outputs/OldNewiOS-1971832-build/OldNewiOS-1971832.ipa，SHA256=1dbba83d1afba18cc31840c7017ab751afe235df99ffdfbcd1c96b864cbc5f27；iOS27原生API与Music两次启动结果仍待返回，不能称白屏修复。用户再次确认同一份原始Music在真机也白屏。

- 原生367结果：GLKit通过，UIKit appearance、SSVCookieStorage共享/显式用户隔离/自定义响应头与HTTP Cookie检查均通过。新增JSC nil对照在oldnewios_ci_js_nil_kinds直接从协程栈创建VM导致JSC::sanitizeStackForVM退出；这是测试oracle错误，生产worker与客体nilObject调用已执行，后续JSC检查尚未完成，不能归为生产桥接崩溃。已改对照为真实pthread。原版1603.4.2及保留缓存1710.5.1两次180秒仍广播白屏，每次5个[JAVASCRIPT-EXCEPTION]，cookieOwnerObject异常未消失；脚本此前确实两次set cookie，需查真实写入/读回链。WebKit Safari-601.1.56与当前源码均将ObjC nil转换为undefined，不得用null或假Cookie绕过。新增仅CI的Foundation返回寄存器及Cookie属性键/数量观察，不输出Cookie值、不改客体行为；下一轮不重复打相同生产IPA。

- 2026-12-13：368/9d8ce2c 仅测试插桩编译失败，无应用结果。369/b8fc663 的 GLKit 通过，HTTP 回环 /echo 超时阻塞了后续 Cookie/JSC 断言。首次和缓存重启 180 秒均为广播白屏，均有两次 set、两次空查询和 5 条 JS 异常。不要逐个缺口反复构建；先对准备好的源码执行跨框架静态扫描，可给 scripts/scan_cached_framework_contracts.py 重复传 --trace 复用历史接收类/方法及返回零的 C 函数记录。缺失候选不等于实际阻塞，已声明不等于语义正确。日期解析、StoreServices 分区和 JSC 引用的合并修复需要 iOS27 行为验证及两次在线页面截图。

- 公开370/056b550（49008492390）设备IPA已下载校验并交付，Xcode 27.1，SHA256 d7321fc4616d1714cf539dac855d2d3fe023600d0b913a400555b1ace4924f69。原生日期/Cookie分区、JSC引用及C API通过，随后 setException:nil 未清除异常导致断言失败。原版首次1603.4.2及缓存1710.5.1均读回两条Cookie，cookieOwnerObject异常消失，但180秒广播仍是白屏。两次均报 eligibilityForService() 返回 undefined，读取 r.accountStatus 失败。报告 D:/OldNewiOS/outputs/native-056b550-first/MusicIOS9.3。后续提交区分JS清除异常与抛出undefined、补StoreServices匿名订阅能力及回调，仅做静态核对，不在056b550中，尚无新原生界面结果；禁止伪造订阅或把静态方法数当成修复证据。

- 公开371/c477f51（49062164858）设备IPA已下载校验并交付，Xcode 27.1，SHA256 13841f01bd30a4af8b1ec415410bcc0b1169cd6aedce5dede44beaa800bb16b1。原生文字测量/阴影复制、订阅能力、JSC异常清理及HTTP通过；两次原版回放均无JAVASCRIPT-EXCEPTION，但180秒广播页仍白，Actions绿色不等于UI成功。报告 D:/OldNewiOS/outputs/native-c477f51-first/MusicIOS9.3。使用匹配客体的请求头静态核对841项配置存在 radioTab.grouping 和 featured。原版 getBag 从 StoreURLBag 读 JSManagedValue；更新链通过异步 ISLoadURLBagOperation 弱引用取结果。后续通用NSOperation保留任务到完成回调结束及弱引用回归尚未原生验证，不在c477f51中，不能断言白屏根因。下一批查 _updateWithBag:、jsValueForProperty: 到 open:::::、send: 的调用链。

- 公开372/a135aa1：NSOperation异步回调保活原生通过，原版读到841项配置，XHR在SSVFairPlaySAPSession等候未实现的完成回调；开始使用排除上下栏的正文像素检查。自动真机日志最后可确认a135aa1，不能把旧日志当新构建。
- 公开378/8f0d0e8（49099437396）：设备IPA已校验交付，全部iOS27原生API通过，包括字典观察者、富文本默认初始化后追加/绘制和结构体返回测试。首次原版已通过native accessibility实际点击OK，随后145秒本地正文显示且页面切换有响应；广播180秒正文仍空，缓存重启仍缺广播标签。两次均无JS异常、isRadioAvailable实际返回true；第二次仍缺establishSessionWithCompletionBlock:与getAdminStatusWithOptions:resultBlock:，不能称完整UI或真机已修复。补齐通用SAP失败回调与社交权限同步/异步失败回调，待下一轮原生验证。真机最后自动日志仍14dcba7，不得冒充8f0d0e8真机结果。
- 公开375/60a5b21与376/14dcba7均已交付，用户仍反馈真机白屏；真机自动日志已确认14dcba7。375原生文字绘制/缓存/商店请求头检查通过，但原版错误弹窗仍只有Alert/OK；376补文档action后变为Alert/Button 0。377/fc20269（49095516814）修通用富文本默认初始化后，原版首次广播页已实际显示完整Item Not Available标题、商店不可用正文和OK；本地空库正文正常，保留缓存重启仍只有本地页与播放列表，不能称完整在线UI恢复。377设备IPA已校验交付；原生API在新增矩形测试的错误结构体调用处panic，不能称后续断言通过。原版回放没有启用native输入驱动，未实际关闭弹窗；下一轮启用probe_input_driver并修测试的隐藏返回地址。缓存重启140个资源全部通过摘要校验本地复用。下一批集中修Foundation通用isNS类型判断和ISURLBagObserver的bagDidChange:字典参数（此前错误传加载器，原版静态代码证实应传字典），待原生验证。
- 公开373/e66bd27（49080788634）：设备IPA已交付，用户仍反馈白屏。原生plist、请求快照、禁网/取消及HTTP回调通过。首次启动广播请求实际HTTP 200，4861字节HTML跳转页不是所需的ITML，解析失败后原版创建错误页，但SKUIAttributedStringView宽高都是0。缓存重启时实际停在播放列表，不能算两次广播验证。后续集中修复通用缓存键所有权、字体、富文本和商店请求头，分开验证本地页和广播，出现错误提示也不等于联网内容成功，不替代原版UI。

- 2026-12-14：02d4285设备IPA已下载校验交付（SHA256 b25ac1052833e91643a62e37983bec797424fed338de0e0ae1b884615a400762）。401/a26365e复用400确切宿主执行iOS27原生API，含独立libobjc oracle的runtime contracts全部通过；后续测试提交未改变生产运行时。399两次原版Music仍失败：首次正文白，缓存断网重启虽五标签可切换/本地歌曲可见，但三个正文页白、FUSE.New.AllGenres未本地化、导航/迷你播放器/页眉缺失、加号黑块。用户新真机截图仅两个标签，安装提交未确认；不能用模拟器五标签覆盖真机反馈。自动真机日志最后仍45d763a旧进程。
- 最新用户质问批量扫描仍漏项：已有日志中的缺口未纳入同批修复与界面验收不足必须承认。新批按通用UIKit能力集中补navigation palette真实挂载/布局/移除、UIImage cap/orientation借现代UIKit按尺寸缓存绘制且接通UIImageView图层链、HeaderFooter测量/floating状态/AutomaticDimension；保留显式零高度。静态发现Music页眉还有自己的字体高度链，不能断言基类测量已解决零高度。扫描新增按具体客体继承链归属宿主实现、客体override屏蔽与同一provider分组；1244组只是覆盖候选，不是1244项缺失或修复。新增iOS27独立直接UIKit像素oracle和容器集成，尚待新构建/行为验证，不能提前称UI通过。保留未跟踪operations_probe.rs。

- 402/d34ac13设备IPA已交付D:/OldNewiOS/outputs/OldNewiOS-d34ac13-build/OldNewiOS-d34ac13.ipa（SHA256 711dea242f4de15051c3f7ed0e3d78fce1829d8602cb73734f3657d07101272b，Xcode27.1）。原生GLKit全部通过；runtime contracts再次通过，新UI批次在首个tile像素oracle失败：桥接输出上下行倒置，后续API未执行，不能称它们回归失败。已查明生产快照复制多做一次CTM翻转，下一提交删除多余翻转并把UI测试改为遍历独立场景后汇总，失败时不发成功marker，继续旧API测试。
- 402原版两次回放无fatal/JS异常，首次正文白；缓存断网重启7次点击全部执行，145/180/210/240/270秒五图已实际查看，本地歌曲可见，三个正文仍白，头像搜索/最近添加/迷你播放器和加号黑块均未恢复，不能称新UI批次解决主要画面问题。页眉自己的字体高度链仍需定位。扫描新增识别真实Class 0x… (metaclass "Name",…)的类方法日志（旧正则漏报）；4项本地扫描测试通过只是逻辑证据。下一轮仅重验像素/容器API并独立交付修正设备包，不重复把已知白屏的旧截图当成新验证。

- 403/3a1e995设备IPA已校验并交付D:/OldNewiOS/outputs/OldNewiOS-3a1e995-build/OldNewiOS-3a1e995.ipa（SHA256 14884ea0ab18d8434043eb045e05c762497b03087bafd1bb08917485aca08af4）。全部既有原生API通过，新增UI矩阵完整执行后仍97项差异：48个UIImageView像素、48个UIImage.draw像素和1个全局alpha恢复后的实际填充。导航palette/页眉测量断言通过，但不能据此称Music相应界面恢复。403是API-only，没有新的原版页面回放。用户最新反馈真机仍一样，具体安装提交未核验；保留402五图仍白页及缺控件结论。
- 下一批集中修真实绘制链：UIImage直接绘到目标位图，去掉中间快照；支持的位图格式把fill/image/clear直接桥到宿主CoreGraphics，传原始byte order、CTM、alpha、blend、interpolation且复用客体像素缓冲，宿主拒绝的格式保留既有fallback。此前Drawer实际没有使用context全局alpha/blend。新增独立Quartz对照覆盖28混合模式×3alpha×RGBA/BGRA、行与外界保护字；不能把这个桥接说成所有path/clip/shadow能力已齐。
- 同批补UICollectionView supplementary注册/独立复用/尺寸预置/附加视图属性及z/显示结束回调/可见路径查询，FlowLayout实际生成并预留标准header/footer空间（含delegate尺寸）；此前注册dequeue空实现且布局跳过全部非cell类别。Decoration仅保留正确attributes元数据，注册呈现仍未完成，不能称所有collection类别支持。新增原生custom layout附加视图滚动复用和标准Flow header占位检查。准备+完整CI插桩+403条消息/3类宏语法及4项扫描逻辑检查通过，仅静态证据，iOS27新行为与五页画面尚待下一轮。保留operations_probe.rs。

- 404/bce029e设备IPA已校验交付D:/OldNewiOS/outputs/OldNewiOS-bce029e-build/OldNewiOS-bce029e.ipa（SHA256 34d75724c5fc7f3552ac262a809f34f9c455698b7d0980daf392044ce30213f1）。iOS27全部API通过，包括192项图片呈现/绘制像素对照、28mode×3alpha×RGBA/BGRA、supplementary注册/滚动复用/标准Flow header占位；这些仍不等于Music修复。404原版首次正文白，保留缓存断网重启7点击均执行，但145/180/210/240/270五图实际查看仍三个正文空白、头像/搜索/最近添加/迷你播放器缺失和加号黑块。五图合成D:/OldNewiOS/outputs/native-bce029e-first/Music-five-pages-bce029e.png；整个run failure，设备success。用户再次明确真机仍一样并质问反复打包，不能用通用接口检查进展替代Music界面进展。
- 当前转向直接阻塞链，暂停试探性新增IPA：原版确实创建SKUIContentUnavailableView及两段SKUIAttributedStringView，但setLayout:nil且尺寸0×0，因此网络失败提示也不可见。此前58点仅证明下层SKUILayoutCache存在非零布局，未证明上层SKUIViewElementTextLayoutCache按元素/整数宽度的索引写入与回查命中。新增50个只读SDK观察点涵盖request.width/NEON转整数、NSRange索引、每宽度字典、weak identity map的key写入/查询、底层布局取回与view赋值；只修改manifest/观察计划，复用404确切宿主，不重新编译或造新IPA。缓存回查原因尚未证实，禁止提前称NSMap/CPU conversion为根因。
- 2026-12-15 最新真机：23fc199 用户确认不再闪退、可以播放歌曲，但没有迷你播放器；歌曲元数据的错误明确为空白/“未知”，不能称完整 UI 已恢复。自动回传快照 D:/OldNewiOS/outputs/live-logs/23fc199-Music-0122Z.txt 确认提交。静态原版 MusicTabBarController._updateMiniPlayerVisiblity 直接判断 player.feeder 是否为 nil，而兼容层确实缺该方法；下一批通用补查询队列/重复及revision标识/索引/当前曲目队列关联、真实媒体元数据对象，保留原版显示与挂载代码。导入端扩展各 AVFoundation metadata format 的 ID3/iTunes 字段，已有目录下次启动前补读且保留曲目 ID、文件和原有非空值；原文件无标签仍未知。仅打真机包，尚无新真机显示通过。
- 同批原版87项返回类型核对发现 MPAVItem.duration 实际为24字节CMTime，旧实现却返回double；durationIfAvailable才是double。新批共用现有CoreMedia ARM32值布局并用宿主CMTimeMakeWithSeconds转换，两个控制器时长入口改调用durationIfAvailable。i32/u32旧枚举返回占用同一32位寄存器，不把符号性差异当结构返回错误。仅静态证据，尚待Xcode编译和真机。
- 419/1e061cb 无可交付IPA：两个iOS27 SDK的原生桥接与ImportedMusic.swift类型检查通过；Rust生产编译仅报playback_metadata::property把普通&str传给get_static_str的E0521。所有调用均为固定键，修正为&'static str；不把该轮算真机UI通过。下一轮仅打设备IPA。
- 2026-12-15 最新截图与 f04bcac 真机自动日志：全屏播放页只有默认封面/灰底/收起箭头，曲名、进度条和播放按钮未显示，仍未通过。快照 D:/OldNewiOS/outputs/live-logs/f04bcac-Music-0246Z.txt。effectView 缺失实际发生在 MusicNowPlayingFloatingButton.layoutSubviews，只影响按钮背景，不能再称它是整页空白的直接原因。原版 MPUVibrantContentEffectView 初始化确实创建单独 contentView 并通过 MPUPinningView.setMaskView 使用；宿主 UIView 缺 maskView/setMaskView，CALayer 虽保存 mask 但合成和 display 遍历完全忽略它。新批通用补独立遮罩所有权/布局/绘制、GPU离屏透明度遮罩及嵌套复用缓存，保留原版内容与视觉代码，不按 Music 替换页面。两个新模块以31个实际GLES函数签名完成Windows类型脚手架编译，仅局部编译证据，无GPU/应用行为通过。presentationController、私有backdrop和混合滤镜仍有缺口，不能称所有UI已修复。
- 421/b6154ff 无可交付IPA，Rust完整编译仅报 Matrix::from 同名固有函数优先匹配导致E0308；改为原合成器使用的 <Matrix<4> as From<_>>::from。离线脚手架此前没有包含该固有函数，已改为包含真实engine/src/matrix.rs；仍非iOS渲染通过。下一轮只打设备包。
