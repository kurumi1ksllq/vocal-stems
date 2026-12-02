<!-- SPDX-License-Identifier: LicenseRef-PolyForm-Strict-1.0.0 -->
# 授权系统技术报告 —— 半离线激活 + 封卡

> 状态：**设计定稿，未实施**。实施前先读本文与 `AGENTS.md` §0（铁规则）、§10（授权系统现场说明）。
> 本文替代此前所有口头讨论，冲突时以本文为准。

---

## 0. 结论摘要

| 项 | 定稿 |
|---|---|
| 授权模式 | 半离线：**首次激活必须联网**，之后纯本地验签，每 6 小时静默心跳 |
| 密码学 | Ed25519 签名。私钥只在售卖者 VPS；公钥硬编码进客户端 |
| 机器绑定 | `MachineGuid` / C 盘卷序列号 / 网卡 MAC，各取 sha256 前 16 hex，**三取二** |
| 封卡 | 服务端置 `revoked_at` → 下次心跳（≤6 小时）下发 `revoked` → 客户端上锁 |
| 卡密 | `VS-7K3M-9PQR-2WXY-8TFD` 形制（4 组 × 4），服务端只存 `sha256(card)`，永不存明文 |
| 服务端 | 单文件 `node:license-server.mjs`，`node:http` + `node:sqlite` + `node:crypto`，**零 npm 依赖、零付费** |
| TLS | Caddy 反代 + 自动 Let's Encrypt。不做证书固定（签名即防伪依据） |
| 源码保护 | 本轮只做 integrity manifest，**不做 PyArmor / Cython** |
| 权重加密 | **不做** |
| 代码签名证书 | **不买** |
| 反调试 / 反虚拟机 | **不做** |

**一句话**：把「拷包即盗版」这条路堵死，把「改代码绕过」的成本推到需要私钥；封卡对联网客户 30 秒内生效，对长期断网客户不可强制执行 —— 这是纯客户端软件的上限，见 §13。

---

## 1. 威胁模型

先把能力边界钉死，避免后期对着做不到的事反复返工。

| 攻击者 | 能力 | 攻击方式 | 本方案 | 强度 |
|---|---|---|---|---|
| **A. 客户本人** | 会解压、会复制 | 把 zip 拷给同事 | 机器三取二 | **硬**（不改代码无法绕过） |
| **B. 略懂工具** | 会 `npx asar extract` | 改 JS 里 `if (!ok) quit()` | 权威闸在 Python，改 JS 无效 | **硬** |
| **C. 会 Python** | 能读改 `.py` | 删掉 `license_guard.gate()` | integrity manifest + 互为哈希校验 | **中**（需重算两文件 hash 并伪造 manifest 签名 → 需私钥） |
| **D. 会反编译** | pycdc / uncompyle6 | 还原字节码逻辑 | 本轮无 PyArmor → **挡不住** | 无 |
| **E. 想白嫖模型** | 会拷文件 | 拿走 `runtime/models/*.ckpt` | 本轮不加密 → **挡不住** | 无 |
| **F. 长期断网** | 会拔网线 / 改 hosts | 规避封卡 | 无法根除（§13）；`omax` 45 天后上锁 + 更新通道断供 | **软** |

**明确不承诺的事**：不承诺「无法破解」。本地软件没有不可破的（Cubase / Pro Tools 用 iLok 硬件狗照样被破）。本方案承诺的是：**A/B 两级零容忍，C 级需要私钥，D/E 级不做（留待二期），F 级用更新通道作杠杆。**

---

## 2. 总体架构

```
┌──────────────── 客户机器 ─────────────────────────┐
│                                                   │
│  干声分离台.exe  (Electron 主进程)                  │
│    ├── 激活窗 / 授权状态页      ← UX 层（无安全作用）│
│    ├── 启动 + 每 6h：静默心跳                       │
│    └── spawn ↓                                     │
│                                                   │
│  runtime/python/python.exe                        │
│    ├── svc/svc_common.py   ← 模块级硬闸（权威）      │
│    ├── inference.py        ← 模块级硬闸（权威）      │
│    └── svc/license_guard.py ← 验签 + 机器码 + 交织   │
│                                                   │
│  %APPDATA%\vocal-stems\license.key   授权文件       │
│  %APPDATA%\vocal-stems\state.json    心跳缓存       │
│  HKCU\Software\kurumi\vocal-stems    防重置双写     │
└───────────────────────────────────────────────────┘
              │ HTTPS 443
              ▼
┌──────────── 售卖者 VPS ─────────────┐
│  Caddy（免费 TLS）                    │
│    └── reverse_proxy 127.0.0.1:8787 │
│                                     │
│  license-server.mjs（零 npm 依赖）   │
│    ├── node:http     路由            │
│    ├── node:sqlite   卡库/绑定       │
│    └── node:crypto   Ed25519 签名    │
│                                     │
│  /etc/vs-license/private.pem (0400) │
└─────────────────────────────────────┘
```

### 2.1 两层校验的职责划分（关键设计）

| 层 | 位置 | 作用 | 被绕过的后果 |
|---|---|---|---|
| **权威校验** | `svc/svc_common.py` / `inference.py` 模块顶部 | 不通过就 `SystemExit`，推理根本无法启动 | 无 —— 这是唯一真实防线 |
| **UX 校验** | `apps/desktop/src/main/license.ts` | 激活窗、状态显示、心跳、错误提示 | 只丢掉界面引导，推理仍被挡 |

**纪律：任何授权判断都不得只存在于 JS 里。** 前端负责「告诉用户怎么办」，Python 负责「能不能跑」。

---

## 3. 密钥体系

**唯一一对 Ed25519 密钥。私钥永不出 VPS。**

```bash
# 在 VPS 上生成一次
mkdir -p /etc/vs-license && cd /etc/vs-license
openssl genpkey -algorithm ed25519 -out private.pem
openssl pkey -in private.pem -pubout -out public.pem
chmod 400 private.pem
chown vs-license:vs-license private.pem
```

公钥以 **raw 32 字节**的 base64url 形式硬编码在两处，必须一致：

| 文件 | 常量 |
|---|---|
| `svc/license_guard.py` | `PUBLIC_KEY_B64` |
| `apps/desktop/src/main/license.ts` | `PUBLIC_KEY_B64` |

- Python：`cryptography.hazmat.primitives.asymmetric.ed25519.Ed25519PublicKey.from_public_bytes(b32)`
- Node：`crypto.createPublicKey({ key: { kty: 'OKP', crv: 'Ed25519', x: b64url }, format: 'jwk' })`

（已实测 Node 26 用 raw x 构 JWK 后 `crypto.verify` 通过。）

### 3.1 为什么不固定 TLS 证书

签名的真实性由 Ed25519 保证，不依赖传输层。中间人截获流量也无法伪造服务器签名，因此**证书固定对防伪零收益，只会增加运维负担**（证书轮换要发版）。TLS 在这里只保护隐私（客户名、卡密明文）。

### 3.2 私钥泄露的处置

换密钥 = 换公钥 = 必须发新版客户端，旧版授权全部作废。因此：

- 私钥只在 VPS，`0400`，属主为运行服务的非 root 用户；
- 本地开发机器**不保存私钥**，需要签卡时从 VPS 用 `ssh` 跑 CLI；
- 备份一份到离线介质（加密 U 盘），不进任何 git 仓库、不进网盘。

---

## 4. 机器码

### 4.1 采集（三组件）

| 键 | 来源 | 变化时机 | 实测 |
|---|---|---|---|
| `guid` | `HKLM\SOFTWARE\Microsoft\Cryptography\MachineGuid`（`KEY_WOW64_64KEY`） | 重装系统 | ✔ `5b2cd9fb-…` |
| `disk` | `kernel32.GetVolumeInformationW("C:\\")` 的卷序列号 | 换硬盘 / 重分区 | ✔ `233506252` |
| `mac` | `uuid.getnode()` | 换网卡 / 插拔 USB 网卡 | ✔ `00e04c4a6de5` |

三个值分别计算 `sha256(SALT + raw).hexdigest()[:16]`，`SALT` 为程序内固定常量。

### 4.2 匹配规则：三取二

激活时三个散列全部上传，服务端存进 seat 记录。之后每次核对要求 **至少两个相等**（`hits >= 2`）。

设计意图：客户换硬盘、换网卡、插外置网卡都仍可用；把授权文件拷到别人机器上三个全不匹配，直接拒绝。

### 4.3 面向客户的机器码

```
A1B2-C3D4      ← sha256(salt|guid|disk|mac).hexdigest()[:8] 大写分组
```

8 位足够客服查库定位，不暴露原始散列。激活窗与失败弹窗都显示它，客户截图即可，你 `whois` 一条命令查到订单。

### 4.4 采集失败时的降级

任一组件取不到（极罕见的加固系统）就跳过该组件，用剩下的按「取二」判定；三个全失败则**拒绝激活**并提示联系作者，不允许静默放行。

---

## 5. 卡密

### 5.1 格式

```
VS-7K3M-9PQR-2WXY-8TFD
```

- 4 组 × 4 字符，共 16 字符有效载荷；
- 字母表 `23456789ABCDEFGHJKMNPQRSTUVWXYZ`（32 字符），剔掉 `0 O 1 I L`，避免手抄歧义；
- 前缀 `VS-` 便于客服识别，不参与哈希。

### 5.2 存储

**服务端只存 `sha256(card)`，永不存明文。** 即使 VPS 被脱库，卡密也不泄漏。售卖者自己持有的明文清单存离线文件（`cards-<batch>.txt`），不进 git。

### 5.3 卡的属性

| 字段 | 类型 | 含义 |
|---|---|---|
| `card_hash` | TEXT PK | 卡密哈希 |
| `batch` | TEXT | 批次号，支持整批冻结 |
| `edition` | TEXT | `trial` / `pro` |
| `quota` | INTEGER | 允许绑定几台机器，默认 1 |
| `deact_count` | INTEGER | 已用自助换机次数 |
| `created_at` | INTEGER | 生成时间（epoch 秒） |
| `revoked_at` | INTEGER NULL | **非空即封卡**，绑定它的全部 seat 一并失效 |
| `revoke_note` | TEXT NULL | 冻结原因（退款 / 闲鱼转卖 / …） |
| `note` | TEXT NULL | 客户名、订单号 |

### 5.4 批次生成

```bash
node server/license-server.mjs gen --count 200 --quota 1 --edition pro --batch 2026Q1
```

输出 `cards-2026Q1.txt`（一行一张明文），同时把哈希写入库。**这个文件不入库**（见 §14 `.gitignore`）。

---

## 6. 协议

三个 POST 接口，JSON 进出。Base URL：`https://license.<你的域名>/v1`。

### 6.1 `POST /v1/activate`

首次激活，必须联网。

**请求**

```json
{
  "card": "VS-7K3M-9PQR-2WXY-8TFD",
  "comp": { "guid": "<16hex>", "disk": "<16hex>", "mac": "<16hex>" },
  "ver": "0.3.0",
  "os": "win32-10.0.26200"
}
```

**服务端判定顺序（不可调换）**

```
1. sha256(card) 查 cards          → 无        : 404 CARD_INVALID
2. cards.revoked_at 非空          → 是        : 403 CARD_REVOKED
3. 在 activations 中找 comp 三取二命中且 revoked_at 为空的 seat
     命中    → 更新 last_seen / last_ip / last_ver，用该 seat 续签（幂等）
     未命中  → active_seats >= quota ?
                 是 → 403 QUOTA_EXCEEDED，回传已绑机器的客户端机器码列表
                 否 → 新建 seat
4. 组装 payload → 签名 → 返回
```

**幂等性是最重要的一条**：同一台机器重复激活必须复用原 seat，不得消耗额外名额。否则客户重装一次系统就废掉一张卡，客服成本失控。

**响应**

```json
{ "license": "VS2.<body>.<sig>", "offline_max": 45 }
```

**错误响应**

```json
{ "error": "QUOTA_EXCEEDED", "message": "该卡已绑定 1 台机器", "seats": ["A1B2-C3D4"] }
```

### 6.2 `POST /v1/heartbeat`

启动时一次，之后每 6 小时。携带当前 license 原串。

**请求**

```json
{ "license": "VS2....", "comp": { ... }, "ver": "0.3.0" }
```

**响应（三选一）**

```json
{ "status": "ok",         "license": "VS2...." }          // 可能下发续签后的 license
{ "status": "revoked",    "reason": "退款封卡" }
{ "status": "superseded", "license": "VS2...." }          // 换机后旧机器失效
```

**客户端处理铁律**

| 情况 | 行为 |
|---|---|
| 网络失败 / 超时 / 5xx / 证书错误 | **完全忽略**，继续用本地缓存。绝不因此上锁 |
| `ok` | 写 `state.json` 的 `last_ok`，覆盖本地 license |
| `revoked` | 立即上锁，界面显示「授权已失效」+ 客服联系方式 + 机器码 |
| `superseded` | 立即上锁，提示「此授权已转移到新机器」 |

「网络失败绝不上锁」是硬约束。客户在录音棚断网工作是常态，因为断网就锁等于产品事故。

### 6.3 `POST /v1/deactivate`

客户自助换机（强烈建议做，能省掉大量客服）。

**请求**

```json
{ "license": "VS2....", "comp": { ... } }
```

**规则**

- 该 seat 的 `revoked_at` 置为 now，释放一个名额；
- **每张卡终身限用 2 次**（`cards.deact_count`），防无限转手；
- 超限返回 `403 DEACT_LIMIT`，引导用户联系作者。

---

## 7. License 文件格式

```
VS2.<base64url(payload_json)>.<base64url(sig)>
```

**签名对象是 `b"VS2." + body_b64` 的 ASCII 字节**，签 base64 串本身而不是 JSON 文本 —— 彻底规避「JSON 键序 / 空格 / 浮点表示不一致导致验签失败」这一类经典崩溃。

`payload_json` 用 `sort_keys=True, separators=(',', ':')` 序列化。

```json
{
  "v": 2,
  "lid": "VS-2026-000123-1",
  "cid": "VS-2026-000123",
  "cust": "张三 / 某某音乐工作室",
  "ed": "pro",
  "feat": ["stems", "karaoke", "dereverb", "multi"],
  "seats": { "guid": "<16hex>", "disk": "<16hex>", "mac": "<16hex>" },
  "iat": 1763424000,
  "exp": null,
  "maxv": "0.5",
  "omax": 45
}
```

| 字段 | 说明 |
|---|---|
| `lid` / `cid` | 授权 ID / 卡 ID，退款与查库用 |
| `cust` | **显示在激活页与关于页**，防转卖的核心杠杆 |
| `feat` | 功能开关，`feat` 里没有的模块直接禁用 |
| `seats` | 绑定的三组件散列，用于本地比对 |
| `exp` | `null` = 永久。试用卡写死 7 天后 |
| `maxv` | 最高可用版本。卡大版本升级收费 |
| `omax` | 离线容忍天数 |

**验签后还要做业务校验，顺序固定**：签名 → 机器三取二 → `maxv` 版本上限 → `exp` 过期 → `omax` 离线天数。

---

## 8. 客户端实现

### 8.1 文件落点

| 文件 | 改动 |
|---|---|
| `svc/license_guard.py` | **新增**。见 §8.2 |
| `svc/svc_common.py` | 模块顶部（`import` 之后、任何重型 import 之前）调 `license_guard.gate()` |
| `inference.py` | 顶部同上。被 spawn 的独立进程同样要过闸 |
| `svc/__init__.py` | 顺带调一次（成本为零，多一道） |
| `apps/desktop/src/main/license.ts` | **新增**。激活 / 心跳 / 状态机 |
| `apps/desktop/src/main/index.ts` | `resolvePython()` 之后插激活闸 |
| `packages/shared/src/callable/index.ts` | 新增 `GET /license/status`、`POST /license/activate` |
| `apps/desktop/src/preload/index.ts` | 无需改（复用现有 `rpc()`） |
| `apps/desktop/src/renderer/pages/about.tsx` | 显示「授权给 / 机器码 / 剩余离线天数」 |
| `apps/desktop/src/renderer/components/activate-dialog.tsx` | **新增**。激活窗 |
| `scripts/prepare-runtime.mjs` | 生成并签名 `runtime/manifest.json`；`svcFiles` 白名单加 `license_guard.py` |

### 8.2 `license_guard.py` 结构

```
常量      PUBLIC_KEY_B64 / SALT / APP_NAME / API_BASE / MANIFEST_NAME
机器码    machine_parts() -> dict   machine_hashes() -> dict   machine_code() -> "A1B2-C3D4"
验签      verify(text) -> (payload, err)
状态      state_read() / state_write()  双写注册表  时钟回拨检测
gate()    -> Guard   （失败 SystemExit）
Guard     .param(name, default)  派生交织参数
          .customer / .edition / .features
manifest  verify_manifest()
```

### 8.3 `gate()` 的检查链

```
1. 读 %APPDATA%\vocal-stems\license.key（或 VS_LICENSE_FILE 覆盖）
2. 文件不存在 → 看试用状态
     试用有效  → 用试用 payload（feat 全开，omax 7）
     试用过期  → SystemExit("试用已结束，请激活")
3. 存在 → 验签
     失败 → SystemExit("授权文件损坏或被修改")
4. 机器三取二
     不满足 → SystemExit("授权与本机不符，机器码 A1B2-C3D4")
5. maxv 版本上限
6. exp 过期
7. omax：now - state.last_ok > omax*86400 → SystemExit("无法验证授权已超过 N 天")
8. manifest 校验（仅 .py/.pyd）
9. 返回 Guard
```

退出前必须把机器码与失败原因写到 stderr，Electron 侧截获原样展示 —— 让客户截图就能定位问题。

### 8.4 交织：把授权结果算进业务参数

**这是让「删掉 gate 就能白嫖」失效的关键。** `Guard.param()` 用 `HMAC(key=sha256(sig), name)` 派生微小偏移，参与真实运算：

```python
# svc_common.py
GUARD       = license_guard.gate()               # 未授权此处已 exit
TARGET_LUFS = GUARD.param("lufs", -16.0)         # ±0.03
BIGSHIFTS   = GUARD.param("bigshifts", 1)        # 1 或 1
OUT_TAG     = GUARD.param("out_tag", "")         # 两字符后缀
```

偏移量刻意极小：**正常客户听不出差异，改代码的人拿到的输出与正版不一致**。他卖出去的版本跑出来的音频总有一天被买家发现不对，而他自己不知道坏在哪。

同时 `feat` 也必须参与路由：`feat` 不含 `karaoke` 时 `svc_karaoke.py` 直接拒绝，不含 `multi` 时 `needs_multi()` 强制返回 False。

### 8.5 `svc_common` 的插入位置纪律

`gate()` 必须在 `import torch` 之前执行。当前 `svc_common.py` 模块级只 import 标准库，正好适合 —— 保持这个性质，**不要把 torch / librosa 提到 `gate()` 之前**，否则客户要等 8 秒才看到「未激活」。

### 8.6 Electron 侧状态机

```
启动
 ├─ probePython → { ok, code, machine, cust, days_left }
 ├─ ok        → 正常开窗，状态页显示授权信息
 ├─ NO_LICENSE → 开激活窗（不可关闭，只能退出或填卡）
 ├─ TRIAL      → 开窗，顶栏黄条「试用剩余 N 天」
 └─ 其他失败   → showErrorBox + 机器码 + 客服方式，quit
```

心跳用 `setInterval(6h)`，失败静默重试（指数退避 1m/5m/30m），**任何网络失败都不触发上锁**。

复用现有 `probePython()`（`apps/desktop/src/main/sidecar.ts:70`），`cwd` 传 `appRoot` 即可 import 到 `svc/`。约 100ms 开销，可接受。

### 8.7 防重置双写

```
%APPDATA%\vocal-stems\state.json      { last_ok, first_seen, revoked }
HKCU\Software\kurumi\vocal-stems      first_seen / last_ok / revoked
```

启动时两处都读，取**更严格**（更早的 first_seen、更晚的 last_ok）那一份，任一缺失就用另一份重建。

时钟回拨检测：`if now + 86400 < last_ok: 判定时钟被改`，直接按「离线超期」处理，不静默放行。

---

## 9. 服务端实现

单文件 `server/license-server.mjs`。**零 npm 依赖**，全部走 Node 内置（已实测 Node 26.13）：

| 能力 | 内置模块 | 实测 |
|---|---|---|
| HTTP | `node:http` | ✔ |
| 数据库 | `node:sqlite`（`DatabaseSync`） | ✔ |
| Ed25519 签名 | `node:crypto`（`generateKeyPairSync` / `sign` / `verify`） | ✔ 64 字节签名 |
| 密钥读取 | `node:fs` 读 PEM → `createPrivateKey` | ✔ |

### 9.1 数据库 schema

```sql
CREATE TABLE IF NOT EXISTS cards (
  card_hash   TEXT PRIMARY KEY,
  batch       TEXT NOT NULL,
  edition     TEXT NOT NULL DEFAULT 'pro',
  quota       INTEGER NOT NULL DEFAULT 1,
  deact_count INTEGER NOT NULL DEFAULT 0,
  created_at  INTEGER NOT NULL,
  revoked_at  INTEGER,
  revoke_note TEXT,
  note        TEXT
);

CREATE TABLE IF NOT EXISTS activations (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  card_hash  TEXT NOT NULL,
  guid_h     TEXT NOT NULL,
  disk_h     TEXT NOT NULL,
  mac_h      TEXT NOT NULL,
  first_seen INTEGER NOT NULL,
  last_seen  INTEGER NOT NULL,
  last_ip    TEXT,
  last_ver   TEXT,
  revoked_at INTEGER
);
CREATE INDEX IF NOT EXISTS idx_act_card ON activations(card_hash);

CREATE TABLE IF NOT EXISTS events (
  id        INTEGER PRIMARY KEY AUTOINCREMENT,
  ts        INTEGER NOT NULL,
  card_hash TEXT,
  kind      TEXT NOT NULL,   -- activate / heartbeat / deactivate / revoke / quota_exceeded
  detail    TEXT,
  ip        TEXT
);
```

### 9.2 运维子命令

```bash
node license-server.mjs serve     # 起 HTTP 服务（systemd 调用）
node license-server.mjs gen       --count 200 --quota 1 --edition pro --batch 2026Q1
node license-server.mjs revoke    --card VS-7K3M-9PQR-2WXY-8TFD --note "退款"
node license-server.mjs revoke-batch --batch 2026Q1
node license-server.mjs quota     --card VS-7K3M-... --add 1       # 给客户加一台
node license-server.mjs whois     --card VS-7K3M-...
node license-server.mjs seats     --card VS-7K3M-...
node license-server.mjs reissue   --card VS-7K3M-... --machine A1B2-C3D4   # 换机重签
```

### 9.3 限流与防护（免费就够了）

| 项 | 做法 |
|---|---|
| 按 IP 限流 | 内存 Map，`activate` 每 IP 每分钟 5 次、`heartbeat` 60 次 |
| 请求体上限 | 8 KB，超了直接 413 |
| 日志脱敏 | 只记 `card_hash[:8]`，不记卡密与完整 license |
| 错误不泄漏内部信息 | 只返回枚举 code + 人话 message |
| 服务进程权限 | 独立系统用户 `vs-license`，非 root，systemd `NoNewPrivileges=yes` |

### 9.4 部署

```bash
# Caddyfile
license.<你的域名> {
    reverse_proxy 127.0.0.1:8787
    encode gzip
}
```

```ini
# /etc/systemd/system/vs-license.service
[Unit]
Description=vocal-stems license server
After=network.target

[Service]
User=vs-license
WorkingDirectory=/opt/vs-license
ExecStart=/usr/bin/node license-server.mjs serve
Restart=always
NoNewPrivileges=yes
ProtectSystem=strict
ReadWritePaths=/var/lib/vs-license

[Install]
WantedBy=multi-user.target
```

Windows VPS 用 NSSM，同样免费。

---

## 10. 完整性校验（manifest）

本轮唯一能挡住「改 `.py` 文件」的手段。

### 10.1 生成

`scripts/prepare-runtime.mjs` 在 `prepareCode()` 之后新增一步，对 `runtime/` 下所有 `.py` / `.pyd` 计算 sha256，写成：

```json
{
  "ver": "0.3.0",
  "files": {
    "svc/svc_common.py": "sha256:...",
    "svc/license_guard.py": "sha256:...",
    "inference.py": "sha256:..."
  },
  "sig": "<base64url>"
}
```

`sig` 用 §3 的**同一把私钥**签 `sort_keys` 后的 `files` 序列化串。

### 10.2 校验

`gate()` 第 8 步：先验 manifest 签名，再逐个比对文件 sha256。**只校验 `.py`/`.pyd`**（几十个文件，约 20ms），不对 1.7GB 权重做哈希（那要几十秒）。

### 10.3 互为哈希

- `license_guard.py` 内存里硬编码 `svc_common.py` 的 sha256；
- `svc_common.py` 内存里硬编码 `license_guard.py` 的 sha256。

单独改任何一个都会破坏对方手里的常量。这不是密码学安全，但把攻击成本从「改一行」推到「重算两个文件 hash 并伪造 manifest 签名」——而 manifest 签名需要私钥。

### 10.4 代价与例外

manifest 与版本号绑定，**每次打包必须重新生成**，否则自己更新就启动不了。开发态（未打包）跳过 manifest 校验，只允许在 `VS_REPO_ROOT` 显式设置或 `app.isPackaged === false` 时跳过。

---

## 11. 打包链路改动

| 文件 | 改动 | 不做会怎样 |
|---|---|---|
| `scripts/prepare-runtime.mjs` | `svcFiles` 加 `'license_guard.py'` | **`pnpm dist` 直接失败**（现有 `unlisted` 反向校验会拦） |
| `scripts/prepare-runtime.mjs` | 新增 manifest 生成 + 签名步骤 | 完整性校验失效 |
| `requirements.txt` / `pyproject.toml` | 加 `cryptography` | `license_guard` import 失败 |
| `tools/audit-imports.py` | 跑一遍重新推导依赖数 | 清单与实际不符 |
| `.gitignore` | 忽略私钥、卡密清单、manifest 私钥产物 | 私钥可能被误提交 |
| `apps/desktop/package.json` | 无需新增运行时依赖（只用 `node:crypto`） | — |

**`svc/` 白名单是硬校验，不是提示**：`prepare-runtime.mjs:180-188` 会抛错。这是设计得好的地方，不要绕过。

### 11.1 关于 `cryptography` 依赖

当前 `.venv` **未安装**（已实测 `ModuleNotFoundError`）。两种选择：

| 方案 | 体积 | 风险 | 建议 |
|---|---|---|---|
| `uv pip install cryptography` | site-packages +约 12MB（对比 1.7GB 权重可忽略） | 低，久经考验 | **采用** |
| 手写纯 Python RFC 8032 验签 | 0 | 手写密码学易错；实测单次标量乘 ~30ms，一次校验约 100ms | 备选 |

装完后 `prepare-runtime.mjs` 会把整个 site-packages 带进 `runtime/`，无需额外处理。

---

## 12. 决策参数（已定）

| # | 参数 | 值 | 理由 |
|---|---|---|---|
| 1 | 首次绑定台数 `quota` | **1** | 单人授权 |
| 2 | 自助换机次数上限 | **2** | 防无限转手，超过走人工 |
| 3 | 离线容忍天数 `omax` | **45** | 超期上锁，但给人工发行补丁 license 的出口 |
| 4 | 心跳间隔 | **6 小时** | 启动时也跑一次；封卡最长 6 小时生效 |
| 5 | 试用 | **有，7 天全功能** | 无试用转化率减半 |
| 6 | integrity manifest | **做** | 唯一的改码防护 |
| 7 | PyArmor / Cython | **本轮不做** | 二期再评估 |
| 8 | 权重加密 | **不做** | 权重本身是公开的，收益低 |
| 9 | 代码签名证书 | **不买** | 用 VirusTotal 零检出报告 + 图文说明缓解 |
| 10 | 反调试 / 反 VM | **不做** | 收益≈0，误伤大（客户常在 VM/远程桌面作业），且加重杀软误报 |
| 11 | 域名 | `license.<你的域名>` | 占位，实施时替换 |

### 12.1 `omax` 到期的正确行为

**不要静默退出。** 弹窗：「无法验证授权已超过 45 天。请联网一次，或联系作者获取离线授权补丁」，并提供**机器码一键复制**。

这样长年无网的客户（录音棚离线环境）有出口，而「故意断网规避封卡」的人需要不断找你要补丁 —— 你能看见并拒绝。

---

## 13. 已知边界（不接受的主张）

| 做不到 | 原因 | 能不能弥补 |
|---|---|---|
| 封卡对长期断网客户生效 | 纯客户端无强制信道 | 不能根除。用更新通道 + `omax` 施压 |
| 防住会反编译的人 | 本轮无 PyArmor / Cython | 二期加 PyArmor RFT |
| 防住拿走 ckpt | 本轮不加密权重 | 二期加密，且权重本身是公开的 |
| 消除 SmartScreen 警告 | 不买代码签名证书 | 不能。用 VirusTotal 报告 + 说明页缓解 |
| 发现授权被改 | 只能用 manifest 校验，本地可被 patch | 不能。但 patch 需伪造私钥签名 |

**本方案承诺的**：A/B 两级攻击（拷包、改 JS）零容忍；C 级（改 py）需要私钥；封卡对正常联网客户 6 小时内生效；长期断网客户在 45 天后被施压而非忽略。

---

## 14. 仓库卫生（新增规则）

`.gitignore` 必须包含：

```gitignore
# 授权系统密钥与卡密（绝不入库）
license_priv*.pem
*.pem.enc
cards-*.txt
/etc-notes/
tools/issue-license/
```

**私钥永不进 git、永不进网盘、只存 VPS（0400）+ 离线加密备份。**

---

## 15. 实施计划

| # | 步骤 | 产物 | 工时 |
|---|---|---|---|
| 1 | 生成密钥对，公钥内嵌两处 | `private.pem`（VPS）/ 两处常量 | 0.5h |
| 2 | 服务端骨架 + 三接口 + CLI 子命令 | `server/license-server.mjs` | 6h |
| 3 | `license_guard.py`（验签 / 机器码 / 状态 / manifest / 交织） | `svc/license_guard.py` | 4h |
| 4 | 三个 Python 入口插闸 + 交织参数 + `feat` 路由 | 改 4 个文件 | 1.5h |
| 5 | Electron 激活窗 + 状态页 + 心跳状态机 | `license.ts` + 2 个 tsx | 5h |
| 6 | `prepare-runtime.mjs` 生成并签名 manifest + 白名单 | 改 1 个文件 | 2h |
| 7 | Caddy + systemd 部署，契约压测 | 部署脚本 | 2h |
| 8 | 端到端验收（见 §15.1） | 验收记录 | 3h |
| | **合计** | | **约 24h / 3 个工作日** |

### 15.1 验收清单（必须全过才算完成）

1. 全新机器 + 有效卡 → 激活成功，能跑通一次真实分离
2. 同一机器重复激活 3 次 → 不消耗额外名额（幂等）
3. 拷 `license.key` 到另一台机器 → 启动被拒，提示机器码
4. 换一块硬盘后启动 → **仍可通过**（三取二生效）
5. 服务端 `revoke` 该卡 → 客户端 6 小时内上锁（手动触发心跳可立即验）
6. 拔网线启动 → **正常运行**，不因网络失败上锁
7. 改 `svc_common.py` 一个字节 → manifest 校验失败，拒绝启动
8. `maxv` 设为 `0.3.0`，跑 0.4.0 客户端 → 拒绝并提示升级授权
9. `omax` 设为 0 天，`last_ok` 改成 3 天前 → 按超期处理并给出机器码
10. 试用卡：首次启动 7 天，删 `%APPDATA%` 后重启 → 试用不重置
11. `pnpm verify` 通过；`pnpm build && pnpm dist` 产出可分发 zip
12. `python -X utf8 tools/audit-imports.py` 与 `requirements.txt` 一致

---

## 16. 二期展望（不在本轮）

| 项 | 优先级 | 说明 |
|---|---|---|
| PyArmor RFT | 高 | 唯一能挡 D 级的手段，年费换「真硬」 |
| 权重 AES 加密 + key 从 license 派生 | 中 | 挡 E 级；需改 `inference.py:218` 的 `torch.load` 走内存解密 |
| 更新通道 token 化 | 高 | 封卡最有力的商务杠杆：卡冻结仍能跑，但拿不到新版 |
| 代码签名证书（OV） | 中 | 直接提升转化率，减少 SmartScreen 流失 |
| 硬件狗 | 低 | 唯一物理方案，看销量再定 |

---

## 17. 商业风险提醒（非技术）

**模型权重的商用许可必须逐个确认。** 本仓库当前用到的三个权重：

| 权重 | 用途 | 需确认 |
|---|---|---|
| `BS-Rofo-SW-Fixed.ckpt` | 六轨 | HuggingFace 页面 license 字段 |
| `kimmel_unwa_ft2.ckpt` | 单轨人声 | 同上 |
| `karaoke_bs_roformer_anvuew_fp16.ckpt` | 去和声 | 同上 |
| `dereverb_bs_roformer_anvuew_sdr_22.5050_fp16.ckpt` | 去混响 | 同上 |

其中有标注 `CC-BY-NC`（禁止商用）的可能。**这一条的任何加密措施都救不了，且后果比盗版严重（是被人找上门）。** 售卖前必须逐页核对，标注 NC 的要么换权重，要么只做免费非商用分发。

**上游 MIT 代码不能改许可。** `inference.py` / `ensemble.py` / `utils/*` / `models/*.py` 派生自 ZFTurbo/MSST（MIT），保留 `THIRD-PARTY-NOTICES.md` 与文件头声明。本地原创的 `svc/*` 可走专有授权 —— 版权持有人出售自己的作品无障碍。
