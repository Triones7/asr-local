# 订阅 ASR 服务的接入

ASR Studio 前端已经内置多家云端 ASR 的接入表单。使用订阅服务时，本地只运行网页
（以及可选的下载器），不需要显卡。

## 配置步骤

1. 打开网页 → 右上角设置 → **API**；
2. 在模型选择器里选择服务商（例如“主流模型”或“Qwen”）；
3. 填入该服务商控制台生成的 API Key；
4. Base URL 一般保持默认；如服务商提供了区域端点，按其文档填写；
5. 保存后回到转写页上传音频测试。

密钥保存在浏览器本地存储中，不会上传到本项目。公共电脑上使用后请清理浏览器数据。

## 常见服务商

| 服务商 | 适用模型 | 文档 | 说明 |
| --- | --- | --- | --- |
| 阿里云百炼 / DashScope | Qwen3-ASR-Flash 等 | https://help.aliyun.com/zh/model-studio/ | 国内网络直连，中文效果好 |
| 火山引擎 | 豆包录音文件识别 2.0 | https://www.volcengine.com/docs/6561/1354868 | 需开通语音识别服务 |
| Google Gemini | gemini-2.x（音频理解） | https://ai.google.dev/gemini-api/docs/audio | 支持多模态，长音频按 token 计费 |
| OpenAI | gpt-4o-transcribe / whisper-1 | https://platform.openai.com/docs/guides/speech-to-text | 需要可用网络 |
| Groq | whisper-large-v3 / turbo | https://console.groq.com/docs/speech-to-text | 速度极快，按量计费 |
| Deepgram | Nova 系列 | https://developers.deepgram.com/docs | 支持中文与说话人分离 |
| AssemblyAI | Universal 等 | https://www.assemblyai.com/docs | 异步任务，适合长音频 |
| ElevenLabs | Scribe | https://elevenlabs.io/docs/capabilities/speech-to-text | 多语种 |
| Mistral | Voxtral | https://docs.mistral.ai/capabilities/audio_transcription | 欧洲区服务 |
| Fireworks | Whisper 系列 | https://fireworks.ai/docs | 可自托管权重 |
| NVIDIA NIM | Riva / Parakeet 等 | https://build.nvidia.com/ | 可由企业自建端点 |

## 成本与隐私提示

- 音频会发送到对应服务商，单向传输和留存策略以其条款为准；涉密内容请使用本地模型。
- 按分钟或 token 计费，长音频建议先估算价格，再决定是否改用本地部署。
- 部分服务对单文件大小、时长、并发有限制，具体以官方文档为准。
- 本项目不会代管你的密钥；如果密钥泄露，请立即在服务商后台撤销。
