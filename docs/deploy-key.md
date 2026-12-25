# 저장소 비공개 전환 후: server-dns에 읽기 전용 Deploy key

- **상태: 적용 완료 (12-21).** 저장소 비공개 전환과 이름 변경(`aim-vpn` → `aim-ops`)은 12-19에 했습니다. 아래 이름은 실제로 쓰는 값입니다. server-dns를 새로 만들 때 이 순서대로 합니다.
- **왜 필요한가:** 서버들은 예전에 공개 저장소를 **로그인 없이** 받았습니다. 비공개에서는 그대로 `git pull`이 실패합니다.
- **어디에:** Ansible 제어 노드인 **server-dns 한 곳**이면 됩니다(12-16 제어 노드 전환 이후, `docs/todo.md`).
- **Deploy key란:** 저장소 **하나에만** 쓰이는 SSH 키입니다. 읽기 전용으로 등록하면 이 키가 새어도 저장소를 고칠 수는 없습니다.

---

## 1. 키 만들기 (server-dns)

`[rocky@server-dns ~]$` 프롬프트에서:

```bash
ssh-keygen -t ed25519 -f ~/.ssh/aim-ops-deploy -N "" -C "deploy@server-dns"
```

```bash
cat ~/.ssh/aim-ops-deploy.pub
```

출력된 **`.pub` 한 줄(공개 키)**만 복사합니다. `.pub`이 없는 파일(개인 키)은 절대 복사하거나 채팅·저장소에 올리지 않습니다.

## 2. GitHub에 등록 (웹)

aim-ops 저장소 → **Settings → Deploy keys → Add deploy key**

| 칸 | 값 |
|---|---|
| Title | `server-dns (읽기 전용)` |
| Key | 1번에서 복사한 한 줄 |
| Allow write access | **체크하지 않음** |

## 3. 이 키를 쓰도록 설정 (server-dns)

기존 Ansible 키(`aim-ansible`)와 섞이지 않게 **별명**을 하나 만듭니다.

```bash
cat >> ~/.ssh/config <<'EOF'
Host github-aim-ops
    HostName github.com
    User git
    IdentityFile ~/.ssh/aim-ops-deploy
    IdentitiesOnly yes
EOF
```

```bash
chmod 600 ~/.ssh/config
```

## 4. 연결 시험

```bash
ssh -T github-aim-ops
```

- 처음에는 GitHub 서버 지문을 묻습니다. GitHub 공식 문서 "GitHub's SSH key fingerprints"의 ED25519 값(`SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU`)과 같을 때만 `yes`.
- 성공: `Hi Shinsangseok/aim-ops! You've successfully authenticated, but GitHub does not provide shell access.`
- **시간 초과로 멈추면** 22번 포트가 막힌 것입니다. `~/.ssh/config`의 이 블록에 두 줄을 넣고 다시 시험합니다(GitHub가 443번 포트로도 SSH를 받습니다).

```
    HostName ssh.github.com
    Port 443
```

(기존 `HostName github.com` 줄은 지우고 위 두 줄로 바꿉니다.)

## 5. 저장소 주소 바꾸고 받기

```bash
cd ~/aim-vpn-ansible && git remote set-url origin git@github-aim-ops:Shinsangseok/aim-ops.git
```

```bash
git remote -v && git pull
```

`git pull`이 오류 없이 끝나면 완료입니다. 이후 명령(`ansible/README.md`)은 그대로 씁니다.

---

## 함께 알아 둘 것

| 항목 | 내용 |
|---|---|
| 다른 서버의 비상용 사본 | server-vpn 등의 `~/aim-vpn-ansible`은 더 이상 `git pull`이 안 됩니다. 비상용이라 그대로 둬도 되고, 필요하면 그 서버에서 **다른 키**로 같은 절차를 합니다(Deploy key 하나는 한 서버에만 쓰는 것이 원칙) |
| 팀원 | 문서를 보려면 저장소 **Settings → Collaborators**에서 초대가 필요합니다 |
| 서버 폴더 이름 | `~/aim-vpn-ansible`은 예전 이름 그대로 씁니다. 바꾸면 문서와 습관이 모두 달라져 그대로 두었습니다 |
| 키를 바꾸거나 서버를 없앨 때 | GitHub Deploy keys에서 해당 키 삭제 → 서버의 `~/.ssh/aim-ops-deploy*` 삭제 |
| 키 유출이 의심될 때 | GitHub에서 즉시 삭제하고 새로 만듭니다. 읽기 전용이라 저장소 내용은 바뀌지 않지만, 내용은 읽혔을 수 있습니다 |
