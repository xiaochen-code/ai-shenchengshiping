#!/bin/zsh
set -u

service_name="com.ouzhi.video-director"
user_id=$(/usr/bin/id -u)
service_target="gui/${user_id}/${service_name}"
service_plist="${HOME}/Library/LaunchAgents/${service_name}.plist"
target_url="http://127.0.0.1:8765/"

backend_ready() {
  local http_code
  http_code=$(/usr/bin/curl -sS -o /dev/null -w '%{http_code}' --max-time 2 "$target_url" 2>/dev/null || true)
  [[ "$http_code" == "200" || "$http_code" == "303" ]]
}

open_frontend() {
  /usr/bin/open "$target_url"
  print
  print "欧智后端和前端已经启动：${target_url}"
  print "现在可以关闭这个终端窗口。"
}

if backend_ready; then
  open_frontend
  exit 0
fi

if ! /bin/launchctl print "$service_target" >/dev/null 2>&1; then
  if [[ ! -f "$service_plist" ]]; then
    print "启动失败：没有找到 ${service_plist}"
    print "请确认欧智后台服务已经安装在这台 Mac。"
    print
    read "?按回车键关闭窗口…"
    exit 1
  fi
  /bin/launchctl bootstrap "gui/${user_id}" "$service_plist" >/dev/null 2>&1 || true
fi

if ! /bin/launchctl kickstart "$service_target" >/dev/null 2>&1; then
  print "启动失败：无法启动欧智后台服务。"
  print "请联系维护人员检查 LaunchAgent。"
  print
  read "?按回车键关闭窗口…"
  exit 1
fi

for check_number in {1..30}; do
  if backend_ready; then
    open_frontend
    exit 0
  fi
  /bin/sleep 1
done

print "后台服务已收到启动指令，但 30 秒内没有响应。"
print "为避免中断可能正在执行的视频任务，本启动器没有强制重启服务。"
print
read "?按回车键关闭窗口…"
exit 1
