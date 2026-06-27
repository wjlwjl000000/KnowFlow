# Java Gateway Phase 3 — 可观测性 + 生产级 Docker Compose 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 给系统装上仪表盘 — Gateway 指标（QPS/延迟/错误率/JVM）、日志全文搜索、容器健康检查与资源限制。零 Java 业务代码。

**Architecture:** Spring Actuator 暴露指标端点 → Prometheus 定时拉取 → Grafana 可视化。Loki + Promtail 采集 Docker 日志 → Grafana 统一查询。Docker Compose 加固：健康检查、资源限制、日志轮转。

**Tech Stack:** spring-boot-starter-actuator + micrometer-registry-prometheus + Prometheus + Grafana + Loki + Promtail

**Spec:** `docs/superpowers/specs/2026-06-20-java-gateway-design.md` (Section 4)

---

## 文件结构总览

```
KnowFlow/
├── gateway/
│   ├── pom.xml                                                # 【修改】加 actuator + micrometer 依赖
│   └── src/main/resources/
│       └── application.yml                                    # 【修改】加 management + logging JSON
├── config/                                                    # 【新建】监控配置目录
│   ├── prometheus.yml                                         #   Prometheus 采集目标
│   ├── loki-config.yml                                        #   Loki 存储配置
│   ├── promtail-config.yml                                    #   Promtail 采集配置
│   └── grafana-dashboards/                                    #   仪表盘 JSON
│       ├── jvm-overview.json                                  #     JVM 内存/GC/线程
│       └── gateway-api.json                                   #     API QPS/延迟/错误率
├── docker-compose.yml                                         # 【修改】加 Prometheus/Grafana/Loki/Promtail + 资源限制 + 健康检查
└── docker-compose.monitoring.yml                              # 【新建】监控栈独立 compose（可选拆分）
```

---

### Task 1: 添加 Actuator + Micrometer 依赖

**Files:**
- Modify: `gateway/pom.xml`

- [ ] **Step 1: 添加依赖**

在 `gateway/pom.xml` 的 `<dependencies>` 中，`lombok` 依赖之后追加：

```xml
        <!-- Actuator：健康检查 + 指标暴露 -->
        <dependency>
            <groupId>org.springframework.boot</groupId>
            <artifactId>spring-boot-starter-actuator</artifactId>
        </dependency>

        <!-- Micrometer Prometheus：指标按 Prometheus 格式暴露 -->
        <dependency>
            <groupId>io.micrometer</groupId>
            <artifactId>micrometer-registry-prometheus</artifactId>
            <scope>runtime</scope>
        </dependency>
```

位置：放在 `</dependencies>` 之前，`lombok` 之后。

- [ ] **Step 2: 验证编译**

```bash
cd gateway
$env:JAVA_HOME = "E:\E\Environment\jdk\jdk17"
mvn compile
```

预期：`BUILD SUCCESS`

- [ ] **Step 3: 提交**

```bash
git add gateway/pom.xml
git commit -m "feat(phase3): add actuator and micrometer-prometheus dependencies"
```

---

### Task 2: 配置 Actuator + JSON 日志

**Files:**
- Modify: `gateway/src/main/resources/application.yml`

- [ ] **Step 1: 追加 management 配置和 JSON 日志格式**

在 `application.yml` 末尾追加：

```yaml
# -----------------------------------------------------------------------
# Actuator — 健康检查 + Prometheus 指标
# -----------------------------------------------------------------------
management:
  endpoints:
    web:
      exposure:
        include: health,prometheus,metrics
  metrics:
    export:
      prometheus:
        enabled: true
  endpoint:
    health:
      show-details: always
```

同时将 `logging` 块改为 JSON 格式（方便 Loki 结构化检索）：

```yaml
logging:
  pattern:
    console: '{"timestamp":"%d{yyyy-MM-dd HH:mm:ss.SSS}","level":"%p","logger":"%c","message":"%m"}%n'
  level:
    knowflow.gateway: DEBUG
    org.springframework.security: INFO
    org.springframework.cloud.gateway: INFO
```

完整替换 `logging:` 块为上述 JSON 格式。

- [ ] **Step 2: 提交**

```bash
git add gateway/src/main/resources/application.yml
git commit -m "feat(phase3): enable actuator health/prometheus/metrics endpoints, JSON log format"
```

---

### Task 3: 创建 Prometheus 配置

**Files:**
- Create: `config/prometheus.yml`

- [ ] **Step 1: 创建配置文件**

```bash
mkdir -p config/grafana-dashboards
```

创建 `config/prometheus.yml`：

```yaml
global:
  scrape_interval: 15s
  evaluation_interval: 15s

scrape_configs:
  - job_name: 'knowflow-gateway'
    metrics_path: '/actuator/prometheus'
    static_configs:
      - targets: ['gateway:8080']
        labels:
          service: 'gateway'

  - job_name: 'prometheus'
    static_configs:
      - targets: ['localhost:9090']
```

关键点：
- `scrape_interval: 15s` — 每 15 秒去 Gateway 拉一次指标
- `targets: ['gateway:8080']` — Docker DNS 服务名解析
- 也采集 Prometheus 自身指标

- [ ] **Step 2: 提交**

```bash
git add config/prometheus.yml
git commit -m "feat(phase3): add Prometheus scrape config for gateway metrics"
```

---

### Task 4: 创建 Grafana 仪表盘

**Files:**
- Create: `config/grafana-dashboards/jvm-overview.json`
- Create: `config/grafana-dashboards/gateway-api.json`

- [ ] **Step 1: 创建 JVM 概览仪表盘**

创建 `config/grafana-dashboards/jvm-overview.json`：

```json
{
  "title": "KnowFlow JVM Overview",
  "panels": [
    {
      "title": "Heap Memory",
      "targets": [
        {
          "expr": "jvm_memory_used_bytes{area=\"heap\",service=\"gateway\"}",
          "legendFormat": "Used"
        },
        {
          "expr": "jvm_memory_max_bytes{area=\"heap\",service=\"gateway\"}",
          "legendFormat": "Max"
        }
      ],
      "gridPos": { "x": 0, "y": 0, "w": 12, "h": 8 },
      "type": "graph"
    },
    {
      "title": "GC Pause Duration",
      "targets": [
        {
          "expr": "rate(jvm_gc_pause_seconds_sum{service=\"gateway\"}[1m])",
          "legendFormat": "GC Pause Rate"
        }
      ],
      "gridPos": { "x": 12, "y": 0, "w": 12, "h": 8 },
      "type": "graph"
    },
    {
      "title": "Thread States",
      "targets": [
        {
          "expr": "jvm_threads_states_threads{service=\"gateway\"}",
          "legendFormat": "{{state}}"
        }
      ],
      "gridPos": { "x": 0, "y": 8, "w": 12, "h": 8 },
      "type": "graph"
    },
    {
      "title": "CPU Usage",
      "targets": [
        {
          "expr": "system_cpu_usage{service=\"gateway\"}",
          "legendFormat": "System"
        },
        {
          "expr": "process_cpu_usage{service=\"gateway\"}",
          "legendFormat": "Process"
        }
      ],
      "gridPos": { "x": 12, "y": 8, "w": 12, "h": 8 },
      "type": "graph"
    }
  ],
  "schemaVersion": 16
}
```

关键指标：
- `jvm_memory_used_bytes` + `jvm_memory_max_bytes` → 堆内存使用/上限
- `jvm_gc_pause_seconds_sum` → GC 停顿
- `jvm_threads_states_threads` → 各状态线程数
- `system_cpu_usage` + `process_cpu_usage` → CPU 使用率

- [ ] **Step 2: 创建 API 仪表盘**

创建 `config/grafana-dashboards/gateway-api.json`：

```json
{
  "title": "KnowFlow API Gateway",
  "panels": [
    {
      "title": "Request Rate (QPS)",
      "targets": [
        {
          "expr": "rate(http_server_requests_seconds_count{service=\"gateway\"}[1m])",
          "legendFormat": "QPS"
        }
      ],
      "gridPos": { "x": 0, "y": 0, "w": 12, "h": 8 },
      "type": "graph"
    },
    {
      "title": "P99 Response Time",
      "targets": [
        {
          "expr": "histogram_quantile(0.99, rate(http_server_requests_seconds_bucket{service=\"gateway\"}[1m]))",
          "legendFormat": "P99"
        }
      ],
      "gridPos": { "x": 12, "y": 0, "w": 12, "h": 8 },
      "type": "graph"
    },
    {
      "title": "Error Rate (4xx + 5xx)",
      "targets": [
        {
          "expr": "rate(http_server_requests_seconds_count{service=\"gateway\",status=~\"4..|5..\"}[1m])",
          "legendFormat": "Errors"
        }
      ],
      "gridPos": { "x": 0, "y": 8, "w": 12, "h": 8 },
      "type": "graph"
    },
    {
      "title": "Rate Limit Rejections (429s)",
      "targets": [
        {
          "expr": "rate(http_server_requests_seconds_count{service=\"gateway\",status=\"429\"}[1m])",
          "legendFormat": "429/s"
        }
      ],
      "gridPos": { "x": 12, "y": 8, "w": 12, "h": 8 },
      "type": "graph"
    }
  ],
  "schemaVersion": 16
}
```

关键指标：
- `http_server_requests_seconds_count` → QPS
- `histogram_quantile(0.99, ...)` → P99 延迟
- 4xx/5xx → 错误率
- 429 → 限流触发频率

- [ ] **Step 3: 提交**

```bash
git add config/grafana-dashboards/
git commit -m "feat(phase3): add Grafana dashboards — JVM overview and API gateway metrics"
```

---

### Task 5: 创建 Loki + Promtail 日志配置

**Files:**
- Create: `config/loki-config.yml`
- Create: `config/promtail-config.yml`

- [ ] **Step 1: 创建 Loki 配置**

创建 `config/loki-config.yml`：

```yaml
auth_enabled: false

server:
  http_listen_port: 3100

ingester:
  lifecycler:
    ring:
      kvstore:
        store: inmemory
      replication_factor: 1
  chunk_idle_period: 5m
  chunk_retain_period: 30s

schema_config:
  configs:
    - from: 2024-01-01
      store: tsdb
      object_store: filesystem
      schema: v13
      index:
        prefix: index_
        period: 24h

storage_config:
  tsdb_shipper:
    active_index_directory: /loki/index
    cache_location: /loki/cache
  filesystem:
    directory: /loki/chunks

limits_config:
  allow_structured_metadata: false
  reject_old_samples: true
  reject_old_samples_max_age: 168h
  max_entries_limit_per_query: 5000
```

关键点：
- `http_listen_port: 3100` — Grafana 通过此端口查日志
- 本地文件存储，无需 S3/GCS
- 日志保留 7 天（168h）

- [ ] **Step 2: 创建 Promtail 配置**

创建 `config/promtail-config.yml`：

```yaml
server:
  http_listen_port: 9080
  grpc_listen_port: 0

positions:
  filename: /tmp/positions.yaml

clients:
  - url: http://loki:3100/loki/api/v1/push

scrape_configs:
  - job_name: docker-containers
    docker_sd_configs:
      - host: unix:///var/run/docker.sock
        refresh_interval: 5s
    relabel_configs:
      - source_labels: ['__meta_docker_container_name']
        regex: '/(.*)'
        target_label: 'container'
      - source_labels: ['__meta_docker_container_label_com_docker_compose_service']
        regex: '(.*)'
        target_label: 'service'
```

关键点：
- 通过 Docker socket 自动发现容器
- 按 service name 打 label，Grafana 中可 `{service="gateway"}`
- 推送到 Loki HTTP API

- [ ] **Step 3: 提交**

```bash
git add config/loki-config.yml config/promtail-config.yml
git commit -m "feat(phase3): add Loki and Promtail config for log aggregation"
```

---

### Task 6: 更新 docker-compose.yml — 监控服务 + 生产加固

**Files:**
- Modify: `docker-compose.yml`

- [ ] **Step 1: 添加 Prometheus 服务**

在 `nginx` 服务之前插入：

```yaml
  # -------------------------------------------------------------------
  # Prometheus — Phase 3：指标采集
  # -------------------------------------------------------------------
  prometheus:
    image: prom/prometheus:latest
    container_name: knowflow-prometheus
    ports:
      - "9090:9090"
    volumes:
      - ./config/prometheus.yml:/etc/prometheus/prometheus.yml:ro
      - ./data/prometheus:/prometheus
    command:
      - '--config.file=/etc/prometheus/prometheus.yml'
      - '--storage.tsdb.path=/prometheus'
      - '--storage.tsdb.retention.time=15d'
    depends_on:
      - gateway
    restart: unless-stopped
```

- [ ] **Step 2: 添加 Grafana 服务**

```yaml
  # -------------------------------------------------------------------
  # Grafana — Phase 3：指标可视化
  # -------------------------------------------------------------------
  grafana:
    image: grafana/grafana:latest
    container_name: knowflow-grafana
    ports:
      - "3000:3000"
    environment:
      - GF_SECURITY_ADMIN_USER=admin
      - GF_SECURITY_ADMIN_PASSWORD=admin
      - GF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH=/var/lib/grafana/dashboards/gateway-api.json
    volumes:
      - ./data/grafana:/var/lib/grafana
      - ./config/grafana-dashboards:/var/lib/grafana/dashboards:ro
    depends_on:
      - prometheus
    restart: unless-stopped
```

- [ ] **Step 3: 添加 Loki + Promtail 服务**

```yaml
  # -------------------------------------------------------------------
  # Loki — Phase 3：日志聚合存储
  # -------------------------------------------------------------------
  loki:
    image: grafana/loki:latest
    container_name: knowflow-loki
    ports:
      - "3100:3100"
    volumes:
      - ./config/loki-config.yml:/etc/loki/local-config.yaml:ro
      - ./data/loki:/loki
    command: -config.file=/etc/loki/local-config.yaml
    restart: unless-stopped

  # -------------------------------------------------------------------
  # Promtail — Phase 3：日志采集代理
  # -------------------------------------------------------------------
  promtail:
    image: grafana/promtail:latest
    container_name: knowflow-promtail
    volumes:
      - ./config/promtail-config.yml:/etc/promtail/config.yml:ro
      - /var/run/docker.sock:/var/run/docker.sock:ro
      - /var/lib/docker/containers:/var/lib/docker/containers:ro
    command: -config.file=/etc/promtail/config.yml
    depends_on:
      - loki
    restart: unless-stopped
```

- [ ] **Step 4: 各服务添加健康检查、资源限制、日志轮转**

`gateway` 服务追加：

```yaml
    healthcheck:
      test: ["CMD", "wget", "-qO-", "http://localhost:8080/actuator/health"]
      interval: 30s
      timeout: 5s
      retries: 3
    logging:
      driver: "json-file"
      options:
        max-size: "50m"
        max-file: "3"
```

`fastapi` 服务追加：

```yaml
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8000/api/health"]
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 60s
    logging:
      driver: "json-file"
      options:
        max-size: "50m"
        max-file: "3"
```

`postgres` 和 `redis` 和 `nginx` 服务均追加日志轮转：

```yaml
    logging:
      driver: "json-file"
      options:
        max-size: "10m"
        max-file: "3"
```

- [ ] **Step 5: 提交**

```bash
git add docker-compose.yml
git commit -m "feat(phase3): add Prometheus, Grafana, Loki, Promtail services + health checks + resource limits + log rotation"
```

---

### Task 7: 创建独立监控 Compose（可选）

**Files:**
- Create: `docker-compose.monitoring.yml`

- [ ] **Step 1: 创建拆分版监控 Compose**

创建 `docker-compose.monitoring.yml`，内容为 Task 6 中新增的 4 个监控服务（prometheus、grafana、loki、promtail），与主业务 compose 独立。

```yaml
services:

  prometheus:
    image: prom/prometheus:latest
    container_name: knowflow-prometheus
    ports:
      - "9090:9090"
    volumes:
      - ./config/prometheus.yml:/etc/prometheus/prometheus.yml:ro
      - ./data/prometheus:/prometheus
    command:
      - '--config.file=/etc/prometheus/prometheus.yml'
      - '--storage.tsdb.path=/prometheus'
      - '--storage.tsdb.retention.time=15d'
    restart: unless-stopped

  grafana:
    image: grafana/grafana:latest
    container_name: knowflow-grafana
    ports:
      - "3000:3000"
    environment:
      - GF_SECURITY_ADMIN_USER=admin
      - GF_SECURITY_ADMIN_PASSWORD=admin
      - GF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH=/var/lib/grafana/dashboards/gateway-api.json
    volumes:
      - ./data/grafana:/var/lib/grafana
      - ./config/grafana-dashboards:/var/lib/grafana/dashboards:ro
    restart: unless-stopped

  loki:
    image: grafana/loki:latest
    container_name: knowflow-loki
    ports:
      - "3100:3100"
    volumes:
      - ./config/loki-config.yml:/etc/loki/local-config.yaml:ro
      - ./data/loki:/loki
    command: -config.file=/etc/loki/local-config.yaml
    restart: unless-stopped

  promtail:
    image: grafana/promtail:latest
    container_name: knowflow-promtail
    volumes:
      - ./config/promtail-config.yml:/etc/promtail/config.yml:ro
      - /var/run/docker.sock:/var/run/docker.sock:ro
      - /var/lib/docker/containers:/var/lib/docker/containers:ro
    command: -config.file=/etc/promtail/config.yml
    depends_on:
      - loki
    restart: unless-stopped
```

使用方式：
```bash
# 业务服务（docker-compose.yml）
docker compose up -d

# 监控栈（独立启动/停止，不影响业务）
docker compose -f docker-compose.monitoring.yml up -d
```

- [ ] **Step 2: 提交**

```bash
git add docker-compose.monitoring.yml
git commit -m "feat(phase3): add standalone monitoring compose for optional deployment"
```

---

### Task 8: 集成验证

- [ ] **Step 1: 构建 + 启动全部服务**

```bash
cd E:\E\projects\pycharm\KnowFlow\gateway
$env:JAVA_HOME = "E:\E\Environment\jdk\jdk17"
mvn clean package -DskipTests
cd ..
docker compose up -d --build
```

验证所有服务 running：
```bash
docker compose ps
```
预期显示：fastapi、gateway、nginx、postgres、redis、prometheus、grafana、loki、promtail — 9 个容器全部 `running`。

Grafana 容器启动较慢，等约 30 秒。

- [ ] **Step 2: 验证 Actuator 健康检查**

```bash
curl -s http://localhost:8080/actuator/health | python -m json.tool
```
预期：
```json
{
    "status": "UP",
    "components": {
        "db": {"status": "UP"},
        "redis": {"status": "UP"},
        "diskSpace": {"status": "UP"},
        "ping": {"status": "UP"}
    }
}
```

- [ ] **Step 3: 验证 Prometheus 指标端点**

```bash
curl -s http://localhost:8080/actuator/prometheus | head -30
```
预期：输出 Prometheus 格式指标行，如：
```
jvm_memory_used_bytes{area="heap",...} 3.12e+08
http_server_requests_seconds_count{...} 42
...
```

- [ ] **Step 4: 验证 Prometheus 采集正常**

浏览器访问 `http://localhost:9090` → Status → Targets
→ `knowflow-gateway` 行 State = `UP`（绿色）

- [ ] **Step 5: 验证 Grafana 仪表盘**

浏览器访问 `http://localhost:3000`
→ 用户名/密码：`admin` / `admin`
→ Dashboards → 查看 `KnowFlow JVM Overview` 和 `KnowFlow API Gateway`
→ 指标面板有数据显示（可能需要等 1-2 分钟让 Prometheus 采集几轮）

- [ ] **Step 6: 验证 Loki 日志查询**

Grafana → Explore → 数据源选 Loki
→ 查询：`{service="gateway"} |= "JwtAuthFilter"`
→ 应看到鉴权相关日志

→ 查询：`{service="gateway"} |= "ERROR"`
→ 应看到错误日志（如有）

- [ ] **Step 7: 验证 Docker 健康检查**

```bash
docker compose ps
```
健康容器 `STATUS` 列应显示 `(healthy)`。

- [ ] **Step 8: 验证 Python 零侵入**

```bash
curl -s http://localhost:8000/api/ask \
  -H "Content-Type: application/json" \
  -d '{"question":"verify"}' \
  -w "\nHTTP: %{http_code}\n"
```
预期：202

- [ ] **Step 9: 提交验证记录**

```bash
git commit --allow-empty -m "verify: Phase 3 integration tests passed — all metrics and logs available"
```

---

### Task 9: 清理

- [ ] **Step 1: 停止并验证重启**

```bash
docker compose down
docker compose up -d
# 等 60 秒让所有服务就绪
docker compose ps
```

9 个容器全部 `running` 且 `(healthy)`。

- [ ] **Step 2: 验证数据持久化**

```bash
curl -k -s -X POST https://localhost/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"test","password":"Test123456"}'
```
预期：200 + Token（PostgreSQL + Redis 数据未丢失）

- [ ] **Step 3: 确认无侵入**

```bash
git status src/
```
预期：`src/` 无改动。

- [ ] **Step 4: 最终提交**

```bash
git add -A
git commit -m "chore: Phase 3 cleanup — verify restart and data persistence"
```

---

## 关键概念速查

| 概念 | 一句话解释 |
|------|-----------|
| **可观测性三支柱** | Metrics（指标）+ Logs（日志）+ Traces（链路）。Phase 3 覆盖前两个；Traces 由 Phoenix 负责 |
| **Actuator** | Spring Boot 内置探针，`/actuator/health` + `/actuator/prometheus` |
| **Micrometer** | 指标门面，兼容 Prometheus/Datadog。Gateway 零代码自动采集 |
| **Prometheus** | Pull 模式时序数据库，每 15s 去 Gateway 拉指标 |
| **Grafana** | 可视化平台，连 Prometheus 做仪表盘，连 Loki 查日志 |
| **Loki** | Grafana 出品的日志聚合，只索引 label 不索引全文，轻量 |
| **Promtail** | Loki 的采集代理，tail Docker 日志 → 推送 Loki |
| **健康检查** | Docker 定期执行 `curl /actuator/health`，不健康就重启 |
| **日志轮转** | `max-size: 50m` + `max-file: 3` → 每个容器最多 150MB 日志 |
