# 远程访问与暴露风险

本项目默认只监听 `127.0.0.1`。这是一个有意的安全默认值：服务本身**没有登录、
没有速率限制、没有多用户隔离**，任何能访问端口的人都可以上传音频、提交下载链接、
读取任务结果，并占用你的显卡和带宽。

## 两种推荐方式

### Tailscale（推荐，适合个人多设备）

1. 在主机和访问设备上安装 Tailscale 并登录同一 tailnet。
2. 把 `.env` 改成 `BIND_ADDR=0.0.0.0`，重启服务。
3. 用 `tailscale ip -4` 得到主机地址，访问 `http://<tailscale-ip>:8081`。
4. 在 Tailscale 管理后台用 ACL 限制只有你自己的设备能访问 8081。

优点：不开放公网端口，流量端到端加密，适合传大文件。

注意：tailnet 内任何被授权的设备都能访问，不要把陌生设备加进网络；如果你用
`tailscale serve` 开启 HTTPS，证书会出现在公开的 Certificate Transparency 日志里，
域名（`*.ts.net`）会暴露。不想暴露域名时，直接用 Tailscale IP + HTTP 即可。

### Cloudflare Tunnel（需要公网域名时）

1. 安装 `cloudflared`，创建 tunnel，把 `http://127.0.0.1:8081` 映射到一个域名。
2. **必须**同时配置 Cloudflare Access 策略（邮箱一次性验证码或 SSO），
   否则等于把无鉴权的转写服务公开到互联网。
3. 建议只暴露 8081；8000/8080/8090 保持本机监听。

重要限制：Cloudflare 免费套餐对请求体大小有限制（约 100MB），而本项目支持最大 2GB
的音频上传。大文件通过 Cloudflare 会直接失败，此时请改用 Tailscale 或局域网。

## 不建议的做法

- 在路由器上直接端口映射 8081 到公网。
- 使用没有访问策略的 Cloudflare Tunnel / ngrok / frp。
- 把下载服务当作公开 API 提供给他人。

## 加固清单

- [ ] 保持 `BIND_ADDR=127.0.0.1`，只在需要时临时放开
- [ ] 远程入口前加一层访问控制（Tailscale ACL 或 Cloudflare Access）
- [ ] 定期清理 `data/downloads`
- [ ] 不需要时删除 8000/8080/8090 的端口映射
- [ ] 关注 yt-dlp 安全更新（Dependabot 已配置）
- [ ] 不要把 `.env`、Cookie、日志提交到仓库

## 数据与隐私

音频和文稿都留在本机。下载器会把临时音频写入 `data/downloads`，按
`DOWNLOADER_RESULT_TTL_SECONDS` 自动清理；容器停止时未完成任务会被取消并清理临时文件。
网页端不使用任何第三方统计或遥测。
