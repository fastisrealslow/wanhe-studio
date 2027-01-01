# Wanhe Studio · 晚禾

用于中文短片编辑器和投稿适配器的集成测试。仓库仅提供虚构成年形象和软件测试片段，不包含账号凭证、真实投稿记录、参考账号素材或首月母带。

## GitHub Actions 测试

在 **Actions → Studio checks → Run workflow** 启动 Linux 测试。主分支更新也会触发。无需密钥或本地运行机。

1. 从干净环境安装 Python 3.12、FFmpeg、简体中文字体和固定版本依赖，跑剪辑与发布状态测试。
2. 验证推理资源的 SHA-256 并测试中文语音合成。默认用 Kokoro 生成测试音轨。勾选 full_neural_render 可再从合成人物图验证 CPU 三维动画生成。
3. 从 sample.json 生成口播，默认原速连续取景，四个测试文件按原始时间顺序接合。只有在 index.json 中明确标为同一 take 的相邻分片才可拼接。可以使用一条完整的长镜头，长度不足时中止。生成 H.264 竖屏视频、字幕、横封和可见的 AI 标识。
4. 每帧按 180×320 灰度缩略图第 28 至 196 行检查相邻帧。平均亮度差须低于 3.5，平均绝对像素差低于 10，左侧 13 列绝对差低于 7。这些是固定机位试播的制作参数。另检查画面运动、黑屏、冻结、声画时长、响度和字幕。用内存模拟服务接收实际视频字节，校验身份、摘要、声明及模拟回执。全程不向 B 站投稿。测试产物 studio-preview 保存 3 天。build 是合成音色基线，audition 使用另一条连续中文合成语音和逐字时间。在临时卷模拟同一天连续执行两次，只有第一次可以向模拟服务提交。

输出为 1080×1920。测试片段为压缩代理，输出尺寸不代表原生画质。剪辑器也支持自备并审核过的配音、字级时间、独立表演和固定剪辑单。口播库存可离线使用，无需推理 API。

## 私有运行环境

公开仓库仅启用软件测试。持续运营应按 [Actions 使用条款](https://docs.github.com/en/site-policy/github-terms/github-terms-for-additional-products-and-features#actions) 选择独立云计算资源。避免把有权访问私有资料的运行机接入公开仓库，参见 [运行机安全说明](https://docs.github.com/en/actions/reference/security/secure-use#hardening-for-self-hosted-runners)。

- deploy/production.yml 是未启用模板。仅在受信的私有副本中放入 .github/workflows。将 WANHE_PRIVATE_REPO 设为该私有仓库的 owner/name。限制 main 和 wanhe-production 环境的写入与审批权限，禁用非受信分支执行。使用专属隔离的 Linux 云端 runner，标签 wanhe-cloud。预装 Python 3.12、ffmpeg、ffprobe、fonts-noto-cjk，准备 /srv/wanhe/cache 和 /srv/wanhe/private 持久卷。
- 私有卷根目录存放 config/season01.txt、media/audio/编号.flac 及同名 JSON、media/takes/index.json 与原始表演。每行用竖线分隔三位编号、栏目、标题、口播，分句用斜线。配音 JSON 需有 words、accuracy、sha256，参见 bank.py。素材清单包含 file、frames、sha256。可选同目录的三位编号 JSON 用于指定剪辑单。禁止把凭证放在源码、素材包或参数里。
- 私有环境密钥 WANHE_BILI 接受 JSON，包含 expected_mid、布尔值 accept_public_post 和 cookies 对象或 cookie_info.cookies 列表。至少需要账号本人的 DedeUserID、SESSDATA、bili_jct。只有明确同意公开发布才设置 accept_public_post 为 true。变量 WANHE_CLOUD_READY 设为 1 后，可手动运行 enroll 核对身份并为无稿件账号创建账本。status 只核对状态。仅在明确决定发布时开启 WANHE_LIVE=1。关闭它停止新增投稿。
- 北京时间 21 至 23 点内每天最多一条。调度可能延迟。稿件提交前保存意图，返回不确定时停下并查稿。审核中、账号异常、校验失败、密钥失效或库存用完都停止。挂载卷须保留 ledger.json。接口来自创作中心网页，可能变化，实际账号尚未验证。账号校验或风控要求人工确认时停机，不绕过验证。

## 来源与边界

使用 [LivePortrait](https://github.com/KlingAIResearch/LivePortrait/blob/main/LICENSE) 的 [ONNX 导出](https://huggingface.co/erivandev/liveportrait-onnx/tree/4062d54195acace9126d3518f64706f0c9f50fa8)、[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) 和 [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M-v1.1-zh)。模型由测试步骤按需获取，按各自许可使用。参考 [B 站标注公告](https://www.bilibili.com/opus/1208869908996161576)、[AI 治理公告](https://www.bilibili.com/opus/1065945930120822784) 及 [社区投稿字段示例](https://github.com/kukemc/bili-cli/blob/20427e29d93c68043061946007ad0904003dc63e/src/bili_cli/commands/upload.py#L56-L58)。责任声明与可见角标同时保留。前期脚本拒绝产品推广和医疗承诺。
