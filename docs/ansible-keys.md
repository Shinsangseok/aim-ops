# Ansible 접속 키

## 키 두 종류
| 키 | 개인키 위치 | 공개키 위치 | 용도 |
|---|---|---|---|
| goodee-mlops.pem | 사용자 PC | 모든 서버 | 사람이 PC에서 직접 ssh |
| aim-ansible | server-dns `~/.ssh/aim-ansible` | server-ci, server-vpn 두 대, server-lb 두 대, server-dns-b, server-monitor의 `authorized_keys` | server-dns가 Ansible 실행 |

- aim-ansible 공개키는 비트워든 "aim-ansible 공개키 (server-dns)"에 보관.
- 공개키는 유출돼도 위험 없음. 개인키는 server-dns 밖으로 꺼내지 않음.

## 출발지 제한
각 서버 `authorized_keys`의 aim-ansible 줄 앞에 붙임.
```
from="10.10.2.16" ssh-ed25519 AAAA... ansible@server-dns
```
- 의미: 이 키는 server-dns(10.10.2.16)에서 접속할 때만 통과.
- 막는 것: 개인키 파일만 유출된 경우. 다른 PC나 VPN 사용자 PC에서는 키가 있어도 거부.
- 못 막는 것: server-dns 자체가 장악된 경우. 이때는 키 재발급 + 각 서버 공개키 교체.
- 사람의 VPN 접속·goodee-mlops 접속에는 영향 없음.
- 보안그룹 22 ← 10.10.2.16/32와 함께 두 겹.

## 적용 현황 (12-22)
| 서버 | from 제한 | 백업 |
|---|---|---|
| server-lb | 적용 | `~/.ssh/authorized_keys.bak-20261217` |
| server-ci | 적용 | 같음 |
| server-vpn | 적용 | 같음 |
| server-lb-b (12-21) | 적용 (처음에 `from` 없이 들어가 `sed`로 붙임) | - |
| server-dns-b (12-21) | 처음부터 `from` 제한을 붙여 등록 | `~/.ssh/authorized_keys.bak-20261221` |
| server-monitor (12-21) | 처음부터 `from` 제한을 붙여 등록 | 같음 |
| server-vpn-b (12-22) | 아래 "새 서버 추가 절차"로 등록 | - |

## 새 서버 추가 절차
1. 비트워든에서 공개키 복사.
2. 새 서버 `authorized_keys`에 `from="10.10.2.16" ` + 공개키 한 줄 추가.
3. 보안그룹에 22 ← 10.10.2.16/32 추가.
4. `ansible/inventory-all.ini`에 서버 추가.
5. server-dns에서 `ansible -i ansible/inventory-all.ini all -m ping`.

## 적용 명령 (각 서버)
```
cp ~/.ssh/authorized_keys ~/.ssh/authorized_keys.bak-20261217
sed -i '/ansible@server-dns$/{/^from=/!s/^/from="10.10.2.16" /}' ~/.ssh/authorized_keys; tail -1 ~/.ssh/authorized_keys
```

## 관제 전용 열쇠 (12-21, Ansible 열쇠와 다른 것)
| 열쇠 | 개인 열쇠 위치 | 공개 열쇠가 들어가는 곳 | 할 수 있는 일 |
|---|---|---|---|
| lab-dns | server-monitor `/etc/dnsguard/keys/lab-dns` | server-dns `rocky`의 `authorized_keys` | 속도 제한, 15초 정지 시연 등 처리기의 정해진 명령만 (`from="10.10.2.60"`, 쉘 없음) |
| ci-role | server-monitor `/etc/dnsguard/keys/ci-role` | lab-ci `root`의 `authorized_keys` | 장애 시작·중지·상태만 |

- server-monitor에서 만들고 밖으로 꺼내지 않는다. 공개 열쇠는 `ansible/monitor.yml`이 옮긴다(lab-ci만 손으로).
- 지우기: `ansible/monitor-remove.yml`(server-dns), lab-ci는 `dnsguard-monitor`로 끝나는 줄 삭제.
