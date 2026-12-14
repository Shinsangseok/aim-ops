# Ansible로 VPN 서버 관리

`scripts/*.sh`와 같은 일을 Ansible 플레이북으로 한다. 차이점:
- **멱등**: 몇 번을 실행해도 결과가 같다. 바뀐 게 없으면 `changed=0`
- **개발자 목록을 파일로 관리**: `group_vars/vpn.yml`의 `peers`에 넣고 빼면 추가·삭제가 끝난다
- 셸 스크립트로 이미 발급한 사람은 **기존 키를 그대로 가져온다** (설정 파일 재전달 불필요)

## 구성
| 파일 | 역할 |
|---|---|
| `site.yml` | 플레이북 (패키지, IP 포워딩, 키, wg0.conf, 개발자 설정 파일, 서비스) |
| `group_vars/vpn.yml` | 환경 값과 개발자 목록 ← **평소에 고치는 파일은 이것 하나** |
| `templates/` | `wg0.conf`, 개발자 설정 파일 틀 |
| `inventory.ini` | 대상 서버 (server-vpn 안에서 자기 자신에게 실행) |

## 처음 한 번 (server-vpn에서)
```bash
sudo dnf install -y ansible-core git
git clone https://github.com/Shinsangseok/aim-vpn.git ~/aim-vpn-ansible
cd ~/aim-vpn-ansible
```

## 실행
```bash
sudo ansible-playbook -i ansible/inventory.ini ansible/site.yml --check --diff   # 미리보기 (변경 없음)
sudo ansible-playbook -i ansible/inventory.ini ansible/site.yml                  # 적용
sudo ansible-playbook -i ansible/inventory.ini ansible/site.yml                  # 한 번 더 → changed=0 이면 멱등 확인
```

## 개발자 추가·삭제
`group_vars/vpn.yml`의 `peers`를 고치고 위 "적용"을 실행한다.
```yaml
peers:
  - { name: sangseok, ip: "10.99.0.2" }
  - { name: kim,      ip: "10.99.0.3" }   # 추가: 줄을 넣는다 → /etc/wireguard/clients/kim.conf 생성
```
- 삭제: 줄을 지우고 실행 → 서버에서 즉시 차단, 그 사람의 키·설정 파일 삭제
- `ip`는 한 번 정하면 바꾸지 않는다. 이름·IP가 겹치면 실행 전에 멈춘다
- 반영은 `wg syncconf`(reload)로 하므로 접속 중인 다른 사람은 끊기지 않는다
- 개발자 설정 파일은 개인 키를 포함한다. 1:1로만 전달한다

## 주의
- `/etc/wireguard/wg0.conf`를 손으로 고치지 않는다. 다음 실행 때 플레이북 내용으로 덮어쓴다
- 보안 그룹, FIP, DuckDNS는 플레이북이 관리하지 않는다 (콘솔 작업, 루트 README "사전 준비" 참고)
- VPN 경유 SSH로 접속한 상태에서 실행해도 된다. 만약 VPN이 끊기면 sg-vpn에 임시로 `TCP 22, 내 공인 IP/32`를 추가해 FIP로 접속한다

## 키 교체 (키가 노출됐을 때)
서버 키가 바뀌면 **모든 개발자 설정 파일을 다시 보내야** 한다. VPN을 거쳐 접속한 상태에서 하면 교체 순간 접속이 끊기므로, sg-vpn에 임시 규칙(`TCP 22, 관리자 공인 IP/32`)을 넣고 **FIP로 SSH 접속**해서 진행한다.
```bash
sudo rm -f /etc/wireguard/server.key /etc/wireguard/server.pub      # 서버 키 교체 시
sudo rm -rf /etc/wireguard/peers/<이름> /etc/wireguard/clients/<이름>.conf   # 개발자 키 교체 시
sudo ansible-playbook -i ansible/inventory.ini ansible/site.yml
sudo systemctl restart wg-quick@wg0                                  # 서버 키를 바꿨다면
```
새 `clients/<이름>.conf`를 1:1로 전달하고, 임시 SSH 규칙을 삭제한다.

> 키를 읽는 작업은 `no_log`, 키가 들어가는 템플릿은 `diff: false`라서 `--check --diff`나 `-v`로 실행해도 키가 화면에 나오지 않는다.

## 검증 (2026-12-14, 테스트 환경)
| 시나리오 | 결과 |
|---|---|
| 셸 스크립트로 만든 기존 상태에 적용 | 서버 키·sangseok 키 그대로 유지, 클라이언트 재전달 불필요 |
| 같은 플레이북 2회 실행 | 2회차 `changed=0` |
| 개발자 추가 → 삭제 | 추가 시 키·설정 생성, 삭제 시 wg0.conf에서 제거 + 파일 삭제 |
| 이름·IP 중복 | 실행 전 검사에서 중단 |
| 빈 서버에 새로 설치 | 1회차 설치, 2회차 `changed=0`, 키·설정 파일 권한 600 |
