# Auto Market Data (Ghostfolio 中国场外基金净值同步工具)

用于从同花顺 Fuyao 开放平台获取中国场外基金**单位净值**，自动或手动写入自托管的 **Ghostfolio** 服务。

## 功能特性

- **读取待处理基金**：从 Ghostfolio PostgreSQL 数据库查询 `SymbolProfile` 中 `dataSource = 'MANUAL'` 的基金代码，并支持配置文件排除规则（`exclude_symbols` / `exclude_prefixes`）。
- **代码格式自动转换**：
  - 请求 Fuyao 接口时：移除 `GF_` 前缀，追加 `.OF` 后缀（如 `GF_000001` → `000001.OF`）。
  - 写入 Ghostfolio 时：保留/补全 `GF_` 前缀，移除 `.OF` 后缀（如 `000001.OF` → `GF_000001`）。
- **每日定时 + 缺失重试**：默认每个交易日 `21:30`（`Asia/Shanghai`）执行，自动跳过周末及中国法定节假日；若部分基金当日净值尚未公布，每隔 `30` 分钟仅针对缺失基金重试，最多 `6` 次（可在 `config.yaml` 中调整）。
- **本地 SQLite 状态缓存与 QDII 延迟识别**：
  - 自动从 Fuyao 识别 QDII 基金并缓存在本地 SQLite（`data/state.db`），QDII 基金默认按 `T - 2` 个交易日作为期望净值日期，避免因 T+2 延迟导致每天无效重试。
  - 本地记录每只基金已同步的最新净值日期，当天已获取并写入过的基金在自动同步或重复执行时自动跳过，避免重复请求与重复写入（可通过 `--force` 强制刷新）。
- **Debug 日志模式**：支持在 `config.yaml` 中配置 `debug: true` 或命令行传入 `--debug`，打印各步骤详细的请求与响应日志。
- **手动触发**：支持指定单个/多个基金及历史时间区间（`1w`/`week`, `1m`/`month`, `3m`/`tmonth`, `6m`/`hyear`, `1y`/`year`, `2y`/`twoyear`, `3y`/`tyear`, `5y`/`fyear`）。
- **跨平台运行**：支持 Windows 本地 Python CLI 运行，也支持 Docker 部署到 Linux / 群晖 DS220。

---

## 快速开始

### 1. 准备配置文件

复制模板并填入你的数据库密码、Fuyao API Key 与 Ghostfolio Token：

```bash
cp config.example.yaml config.yaml
```

> 也可通过环境变量覆盖配置：`DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `FUYAO_API_KEY`, `GHOSTFOLIO_BASE_URL`, `GHOSTFOLIO_TOKEN`。

### 2. Windows / 本地 Python 运行

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 1) 初始化：拉取数据库所有 MANUAL 基金近 1 年净值
python main.py sync --range 1y

# 2) 指定单个或多个基金拉取近 1 个月净值
python main.py sync --symbols GF_000001 GF_000002 --range 1m

# 3) 仅拉取最新一条净值（非交易日或强制覆盖缓存需加 --force）
python main.py sync --force

# 4) 开启 Debug 日志调试单个基金
python main.py --debug sync --symbols GF_016701 --range 1y

# 5) 启动每日定时守护模式
python main.py daemon
```

### 3. Docker Compose 部署

1. 将项目目录上传至群晖（如 `/volume1/docker/auto-market-data`），并在同目录准备好 `config.yaml`。
2. 启动定时守护容器：

```bash
docker compose up -d --build
```

3. 手动执行一次历史补录（例如全量补录近 1 年）：

```bash
docker compose run --rm auto-market-data sync --range 1y
```

4. 查看运行日志：

```bash
docker compose logs -f
```
