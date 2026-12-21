# 전환 시험 (발표자 PC 전용). 이 PC에서만 주 DNS로 가는 길을 잠깐 막아, 예비 DNS로 넘어가는지 보여 준다.
# 운영 DNS와 다른 팀원 PC에는 영향이 없다. 끝나면 (Ctrl+C로 멈춰도) 막은 것을 스스로 푼다.
# 실행: failover-test.cmd 더블클릭 (관리자 권한 확인 창에서 "예")
param(
  [string]$Primary = "10.10.2.16",          # 주 DNS
  [string]$Standby = "10.10.2.81",          # 예비 DNS
  [string]$Name    = "gitea.aim.internal",  # 조회할 이름
  [int]$Seconds    = 30                     # 길을 막아 둘 시간(초)
)
$Rule = "dns-failover-test"

# 관리자 권한이 아니면 관리자 권한으로 다시 실행
$me = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
  Start-Process powershell -Verb RunAs -ArgumentList ('-NoProfile -ExecutionPolicy Bypass -File "{0}"' -f $PSCommandPath)
  exit
}

function Ask-Once {
  Clear-DnsClientCache
  $script:r = $null
  $t = Measure-Command { $script:r = Resolve-DnsName $Name -DnsOnly -ErrorAction SilentlyContinue | Where-Object IPAddress | Select-Object -First 1 }
  $sec = "{0:N1}" -f $t.TotalSeconds
  if ($script:r) { Write-Host ("  성공  {0} -> {1}  ({2}초)" -f $Name, $script:r.IPAddress, $sec) -ForegroundColor Green }
  else           { Write-Host ("  실패  {0}  ({1}초)" -f $Name, $sec) -ForegroundColor Red }
}

Write-Host ""
Write-Host "== DNS 전환 시험 (이 PC에서만) ==" -ForegroundColor Cyan

# 이 PC가 예비 DNS 주소를 알고 있는지 먼저 확인 (모르면 넘어갈 곳이 없으므로 막지 않고 끝냄)
$known = (Get-DnsClientServerAddress -AddressFamily IPv4).ServerAddresses
if ($known -notcontains $Standby) {
  Write-Host ("이 PC의 DNS 목록에 예비 DNS({0})가 없습니다. VPN 설정의 DNS 줄에 추가한 뒤 다시 실행하세요." -f $Standby) -ForegroundColor Yellow
  Read-Host "Enter를 누르면 닫힙니다"
  exit
}

Remove-NetFirewallRule -DisplayName $Rule -ErrorAction SilentlyContinue   # 지난번에 남은 것이 있으면 지움
try {
  Write-Host "[0] 막기 전: 평소대로 주 DNS가 답합니다."
  Ask-Once

  New-NetFirewallRule -DisplayName $Rule -Direction Outbound -Protocol UDP -RemoteAddress $Primary -RemotePort 53 -Action Block | Out-Null
  Write-Host ("[1] 이 PC에서 주 DNS({0})로 가는 길을 막았습니다. 이 PC에게는 주 DNS가 꺼진 것과 같습니다." -f $Primary) -ForegroundColor Yellow
  Write-Host ("[2] {0}초 동안 이름을 계속 조회합니다. 지도 화면에서 예비 DNS가 파랗게 바뀌는지 보세요." -f $Seconds)
  $end = (Get-Date).AddSeconds($Seconds)
  while ((Get-Date) -lt $end) { Ask-Once; Start-Sleep -Seconds 1 }
}
finally {
  Remove-NetFirewallRule -DisplayName $Rule -ErrorAction SilentlyContinue
  Write-Host "[3] 막은 길을 풀었습니다. 다시 주 DNS를 씁니다. 지도 화면에서 예비 DNS가 '대기'로 돌아갑니다." -ForegroundColor Cyan
}
Ask-Once
Write-Host ""
Read-Host "Enter를 누르면 닫힙니다"
