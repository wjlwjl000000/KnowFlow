# Java Gateway Phase 3 — 可观测性 + 生产级 Docker Compose 实施计划

> **Status: Completed** (2026-07-03). All 12 tasks implemented and verified.

> **For agentic workers:**** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
>
> **Review status:** `/plan-eng-review` CLEARED (2026-06-27). 18 issues resolved. See [## GSTACK REVIEW REPORT](#gstack-review-report).

**Goal:** 给系统装上仪表盘 — Gateway 指标（QPS/延迟/错误率/JVM）、日志全文搜索、容器健康检查与资源限制。零 Java 业务代码。

**Architecture:** Spring Actuator 暴露指标端点 → Prometheus 定时拉取 → Grafana 可视化。Alloy 采集 Docker 日志 → Loki 存储 → Grafana 统一查询。Docker Compose 加固：健康检查、资源限制、日志轮转。

**Tech Stack:** spring-boot-starter-actuator + micrometer-registry-prometheus + logstash-logback-encoder + Prometheus + Grafana + Loki + Grafana Alloy

**Spec:** `docs/superpowers/specs/2026-06-20-java-gateway-design.md` (Section 4)

---

## 文件结构总览

```
KnowFlow/
├── gateway/
│   ├── pom.xml                                                # 【修改】加 actuator + micrometer + logstash-logback 依赖
│   ├── Dockerfile.gateway                                     # 【修改】加 curl（健康检查用）
│   └── src/main/
│       ├── resources/
│       │   └── application.yml                                # 【修改】management port 8081 + logstash JSON 日志
│       └── java/com/knowflow/gateway/
│           └── config/
│               └── MetricsConfig.java                         # 【新建】MeterFilter URI 归一化（防高基数）
├── config/                                                    # 【新建】监控配置目录
│   ├── prometheus.yml                                         #   Prometheus 采集目标 (gateway:8081)
│   ├── prometheus-alerts.yml                                  #   告警规则（高错误率/高延迟/宕机）
│   ├── loki-config.yml                                        #   Loki 存储 + retention
│   ├── alloy-config.alloy                                     #   Alloy 日志采集配置
│   └── grafana/
│       └── provisioning/
│           ├── datasources/
│           │   └── datasources.yml                            #   Prometheus + Loki 数据源
│           └── dashboards/
│               └── dashboards.yml                             #   仪表盘 provider（引用官方 ID）
├── nginx.conf                                                 # 【修改】access_log → stdout, JSON 格式
├── docker-compose.yml                                         # 【修改】加监控服务 + 资源限制 + 健康检查 + profiles
└── .gitignore                                                 # 【修改】加 data/prometheus, data/grafana, data/loki
```

---

### Task 1: 添加 Actuator + Micrometer + Logstash 依赖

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

        <!-- Logstash Logback Encoder：安全输出 JSON 日志（替代手写 pattern） -->
        <dependency>
            <groupId>net.logstash.logback</groupId>
            <artifactId>logstash-logback-encoder</artifactId>
            <version>7.4</version>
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
git commit -m "feat(phase3): add actuator, micrometer-prometheus, and logstash-logback-encoder dependencies"
```

---

### Task 2: 配置 Actuator 管理端口 + JSON 日志

**Files:**
- Modify: `gateway/src/main/resources/application.yml`

- [ ] **Step 1: 追加 management 配置并修改日志**

在 `application.yml` 末尾追加 management 配置：

```yaml
# -----------------------------------------------------------------------
# Actuator — 健康检查 + Prometheus 指标（独立管理端口，不对外暴露）
# -----------------------------------------------------------------------
management:
  server:
    port: 8081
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

将现有 `logging:` 块替换为：

```yaml
logging:
  level:
    knowflow.gateway: DEBUG
    org.springframework.security: INFO
    org.springframework.cloud.gateway: INFO
    reactor.netty.http.client: INFO
```

同时在 `gateway/src/main/resources/` 下创建 `logback-spring.xml`：

```xml
<?xml version="1.0" encoding="UTF-8"?>
<configuration>
    <appender name="CONSOLE" class="ch.qos.logback.core.ConsoleAppender">
        <encoder class="net.logstash.logback.encoder.LogstashEncoder">
            <!-- 包含 MDC 上下文（traceId/spanId 等，由 Phoenix 填充） -->
            <includeMdcKeyName>traceId</includeMdcKeyName>
            <includeMdcKeyName>spanId</includeMdcKeyName>
        </encoder>
    </appender>
    <root level="INFO">
        <appender-ref ref="CONSOLE"/>
    </root>
    <!-- Gateway 业务日志 -->
    <logger name="knowflow.gateway" level="DEBUG"/>
    <logger name="org.springframework.security" level="INFO"/>
    <logger name="org.springframework.cloud.gateway" level="INFO"/>
    <logger name="reactor.netty.http.client" level="INFO"/>
</configuration>
```

关键点：
- LogstashEncoder 自动处理 JSON 转义（双引号、反斜杠、换行），堆栈跟踪被正确编码为 JSON 数组
- 管理端口 8081 不映射到宿主机，仅 Docker 内部网络可访问
- `reactor.netty.http.client: INFO` 保留 — Gateway 基于 Netty，这是调试路由/代理失败最关键的日志源

- [ ] **Step 2: 提交**

```bash
git add gateway/src/main/resources/application.yml gateway/src/main/resources/logback-spring.xml
git commit -m "feat(phase3): separate management port 8081, logstash JSON logging"
```

---

### Task 3: MeterFilter — 防 Prometheus 高基数指标爆炸

**Files:**
- Create: `gateway/src/main/java/com/knowflow/gateway/config/MetricsConfig.java`

- [ ] **Step 1: 创建 MetricsConfig**

```java
package com.knowflow.gateway.config;

import io.micrometer.core.instrument.config.MeterFilter;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/**
 * Prometheus 指标质量控制。
 * 
 * 问题：Gateway 路由 /api/ask/{request_id}/events 中 request_id 是动态值，
 * 每个唯一 request_id 产生一个时间序列 → 高基数爆炸 → Prometheus OOM。
 * 
 * 解决：将 URI 中数字/动态段替换为占位符，聚合同类请求。
 * 同时过滤 /actuator/health 噪音，避免健康检查请求污染 HTTP 指标。
 */
@Configuration
public class MetricsConfig {

    @Bean
    public MeterFilter uriNormalizationFilter() {
        // 1. 将路径中的数字段替换为 {id}，避免高基数
        MeterFilter normalizeUri = MeterFilter.replaceTagValues(
            "uri",
            uri -> uri.replaceAll("/\\d+", "/{id}")
                      .replaceAll("/[a-f0-9-]{32,}", "/{uuid}"),
            uri -> uri.matches(".*/\\d+.*") || uri.matches(".*/[a-f0-9-]{32,}.*")
        );

        // 2. 过滤健康检查端点噪音
        MeterFilter ignoreHealth = MeterFilter.deny(id ->
            id.getName().equals("http.server.requests") &&
            "/actuator/health".equals(id.getTag("uri"))
        );

        return MeterFilter.compose(normalizeUri, ignoreHealth);
    }
}
```

关键点：
- `replaceTagValues` 将 `/api/ask/abc123-def456/events` → `/api/ask/{uuid}/events`
- `deny` 过滤 `/actuator/health` 请求，避免每 30s 产生一个新时间序列
- **这是 Phase 3 唯一的 Java 新文件**

- [ ] **Step 2: 提交**

```bash
git add gateway/src/main/java/com/knowflow/gateway/config/MetricsConfig.java
git commit -m "feat(phase3): add MeterFilter to prevent Prometheus high-cardinality from dynamic URIs"
```

---

### Task 4: 创建 Prometheus 配置 + 告警规则

**Files:**
- Create: `config/prometheus.yml`
- Create: `config/prometheus-alerts.yml`

- [ ] **Step 1: 创建目录**

```bash
mkdir -p config/grafana/provisioning/datasources
mkdir -p config/grafana/provisioning/dashboards
```

- [ ] **Step 2: 创建 Prometheus 采集配置**

创建 `config/prometheus.yml`：

```yaml
global:
  scrape_interval: 15s
  evaluation_interval: 15s

# 加载告警规则
rule_files:
  - /etc/prometheus/prometheus-alerts.yml

scrape_configs:
  # Gateway — 管理端口 8081（不对外暴露）
  - job_name: 'knowflow-gateway'
    metrics_path: '/actuator/prometheus'
    static_configs:
      - targets: ['gateway:8081']
        labels:
          service: 'gateway'

  # Prometheus 自身指标
  - job_name: 'prometheus'
    static_configs:
      - targets: ['localhost:9090']
```

关键点：
- `targets: ['gateway:8081']` — 通过 Docker DNS 访问 Actuator 管理端口 8081
- `rule_files` 引用告警规则文件

- [ ] **Step 3: 创建告警规则**

创建 `config/prometheus-alerts.yml`：

```yaml
groups:
  - name: knowflow-gateway
    rules:
      # 高错误率：5xx 超过 1 req/s 持续 5 分钟
      - alert: HighErrorRate
        expr: rate(http_server_requests_seconds_count{service="gateway",status=~"5.."}[5m]) > 1
        for: 5m
        labels:
          severity: critical
        annotations:
          summary: "Gateway 5xx 错误率 > 1/s"
          description: "过去 5 分钟平均 5xx 错误率 {{ $value | humanize }}/s"

      # 高延迟：P99 > 10s 持续 5 分钟
      - alert: HighP99Latency
        expr: histogram_quantile(0.99, rate(http_server_requests_seconds_bucket{service="gateway"}[5m])) > 10
        for: 5m
        labels:
          severity: warning
        annotations:
          summary: "Gateway P99 延迟 > 10s"
          description: "P99 延迟 {{ $value }}s"

      # Gateway 宕机：无心跳
      - alert: GatewayDown
        expr: up{job="knowflow-gateway"} == 0
        for: 1m
        labels:
          severity: critical
        annotations:
          summary: "Gateway 不可达"
          description: "Prometheus 无法从 Gateway 抓取指标超过 1 分钟"

      # JVM 堆内存 > 90%
      - alert: HighHeapUsage
        expr: jvm_memory_used_bytes{area="heap",service="gateway"} / jvm_memory_max_bytes{area="heap",service="gateway"} > 0.9
        for: 5m
        labels:
          severity: warning
        annotations:
          summary: "Gateway 堆内存使用 > 90%"
```

- [ ] **Step 4: 提交**

```bash
git add config/prometheus.yml config/prometheus-alerts.yml
git commit -m "feat(phase3): add Prometheus scrape config (gateway:8081) and alerting rules"
```

---

### Task 5: Grafana Provisioning — 数据源 + 仪表盘自动加载

**Files:**
- Create: `config/grafana/provisioning/datasources/datasources.yml`
- Create: `config/grafana/provisioning/dashboards/dashboards.yml`

- [ ] **Step 1: 创建数据源 provisioning**

创建 `config/grafana/provisioning/datasources/datasources.yml`：

```yaml
apiVersion: 1

datasources:
  - name: Prometheus
    type: prometheus
    access: proxy
    url: http://prometheus:9090
    isDefault: true
    editable: false

  - name: Loki
    type: loki
    access: proxy
    url: http://loki:3100
    editable: false
```

- [ ] **Step 2: 创建仪表盘 provider**

创建 `config/grafana/provisioning/dashboards/dashboards.yml`：

```yaml
apiVersion: 1

providers:
  - name: 'KnowFlow'
    orgId: 1
    folder: 'KnowFlow'
    type: file
    disableDeletion: true
    updateIntervalSeconds: 30
    options:
      path: /var/lib/grafana/dashboards
```

- [ ] **Step 3: 创建仪表盘 JSON 文件（引用官方仪表盘 ID）**

Grafana 仪表盘使用官方社区维护的 ID，通过 provisioning 自动导入：

创建 `config/grafana/provisioning/dashboards/default.yaml` （注：Grafana provisioning 通过 API 导入官方 ID）：

```bash
# 实际操作：在 Grafana 启动后执行以下 curl 自动导入官方仪表盘
# （作为 Task 11 集成验证的一部分）
```

> **重要说明：** 官方 Grafana 仪表盘（JVM Micrometer ID `4701`、Spring Boot 2.x Statistics ID `12900`）通过 Grafana.com API 导入。Provisioning YAML 支持 `url` 字段引用 grafana.com 仪表盘。如果离线环境不支持自动下载，改为在 `dashboards.yml` 中配置文件路径，手动下载 JSON 到 `config/grafana/dashboards/` 目录。

更稳健的做法 — 本地声明式引用：

创建 `config/grafana/provisioning/dashboards/dashboards.yml`（更新）：

```yaml
apiVersion: 1

providers:
  - name: 'KnowFlow'
    orgId: 1
    folder: 'KnowFlow'
    type: file
    disableDeletion: true
    updateIntervalSeconds: 30
    allowUiUpdates: true
    options:
      path: /etc/grafana/provisioning/dashboards
```

创建 `config/grafana/provisioning/dashboards/knowflow-jvm.json` — 从 [Grafana.com Dashboard 4701](https://grafana.com/grafana/dashboards/4701-jvm-micrometer/) 导出后放入。同理 `knowflow-api.json` 基于 [Dashboard 12900](https://grafana.com/grafana/dashboards/12900-spring-boot-apm/) 定制。

> **实现时：** 在浏览器中打开 Grafana → 导入 4701 → 按 KnowFlow 需求微调面板 → 导出 JSON → 放入上述路径。两个 dashboard JSON 文件的实际内容由实现时从 Grafana 导出，不在本计划中硬编码（避免 schema 版本偏差）。

- [ ] **Step 4: 提交**

```bash
git add config/grafana/
git commit -m "feat(phase3): add Grafana provisioning — Prometheus + Loki datasources, dashboard provider"
```

---

### Task 6: 创建 Loki + Alloy 日志配置

**Files:**
- Create: `config/loki-config.yml`
- Create: `config/alloy-config.alloy`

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

# 数据删除 — compactor 定期清理过期 chunk
compactor:
  working_directory: /loki/compactor
  shared_store: filesystem
  retention_enabled: true

limits_config:
  retention_period: 168h                    # 7 天自动删除
  reject_old_samples: true
  reject_old_samples_max_age: 168h
  max_entries_limit_per_query: 5000
  allow_structured_metadata: true           # 启用结构化元数据（配合 JSON 日志）
```

关键点：
- `retention_enabled: true` + `retention_period: 168h` — 7 天后自动删除数据（不只是拒绝新数据）
- `allow_structured_metadata: true` — 允许按 JSON 日志中的 level/logger 字段过滤
- schema v13 / TSDB — 当前最新存储引擎
- 本地文件存储，无需 S3/GCS

- [ ] **Step 2: 创建 Alloy 配置**

创建 `config/alloy-config.alloy`：

```hcl
// =========================================================================
// Grafana Alloy — Docker 日志采集（替代已废弃的 Promtail）
// 采集 Docker 容器 stdout/stderr → 推送 Loki
// =========================================================================

discovery.docker "containers" {
    host = "unix:///var/run/docker.sock"
}

discovery.relabel "docker_labels" {
    targets = discovery.docker.containers.targets

    rule {
        source_labels = ["__meta_docker_container_name"]
        regex         = "/(.*)"
        target_label  = "container"
    }

    rule {
        source_labels = ["__meta_docker_container_label_com_docker_compose_service"]
        regex         = "(.*)"
        target_label  = "service"
    }
}

loki.source.docker "containers" {
    host       = "unix:///var/run/docker.sock"
    targets    = discovery.relabel.docker_labels.output
    forward_to = [loki.write.default.receiver]
}

loki.write "default" {
    endpoint {
        url = "http://loki:3100/loki/api/v1/push"
    }
}
```

关键点：
- Alloy 替代 Promtail — Grafana 官方推荐新项目的日志采集方案
- 通过 Docker socket 自动发现容器
- 按 service name 打 label，Grafana 中可 `{service="gateway"}`
- HCL 语法（`.alloy` 格式），不是 YAML

- [ ] **Step 3: 提交**

```bash
git add config/loki-config.yml config/alloy-config.alloy
git commit -m "feat(phase3): add Loki config with retention and Grafana Alloy log collection"
```

---

### Task 7: 更新 docker-compose.yml — 监控服务 + 生产加固

**Files:**
- Modify: `docker-compose.yml`

整份 `docker-compose.yml` 重写为：

```yaml
services:

  # ===================================================================
  # FastAPI — Python RAG 服务，零改动
  # ===================================================================
  fastapi:
    build:
      context: .
      dockerfile: Dockerfile.python
    container_name: knowflow-fastapi
    ports:
      - "8000:8000"
    env_file:
      - .env
    volumes:
      - ./knowledge_base:/app/knowledge_base
      - E:/E/projects/models:/models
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
    restart: unless-stopped

  # ===================================================================
  # Gateway — Spring Cloud Gateway
  # ===================================================================
  gateway:
    build:
      context: ./gateway
      dockerfile: Dockerfile.gateway
    container_name: knowflow-gateway
    ports:
      - "8080:8080"
      # 注意：管理端口 8081 不映射到宿主机，仅 Docker 内部网络可访问
    env_file:
      - .env
    environment:
      - FASTAPI_URI=http://fastapi:8000
    depends_on:
      fastapi:
        condition: service_healthy
      postgres:
        condition: service_healthy
      redis:
        condition: service_healthy
    healthcheck:
      test: ["CMD", "curl", "-sf", "http://localhost:8081/actuator/health"]
      interval: 30s
      timeout: 5s
      retries: 3
    deploy:
      resources:
        limits:
          memory: 512M
          cpus: '1.0'
    logging:
      driver: "json-file"
      options:
        max-size: "50m"
        max-file: "3"
    restart: unless-stopped

  # -------------------------------------------------------------------
  # PostgreSQL — 用户数据持久化
  # -------------------------------------------------------------------
  postgres:
    image: postgres:16-alpine
    container_name: knowflow-postgres
    ports:
      - "5432:5432"
    environment:
      POSTGRES_USER: ${DB_USERNAME:-knowflow}
      POSTGRES_PASSWORD: ${DB_PASSWORD:-change-me}
      POSTGRES_DB: knowflow
    volumes:
      - ./data/postgres:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD", "pg_isready", "-U", "${DB_USERNAME:-knowflow}"]
      interval: 30s
      timeout: 5s
      retries: 3
    logging:
      driver: "json-file"
      options:
        max-size: "10m"
        max-file: "3"
    restart: unless-stopped

  # -------------------------------------------------------------------
  # Redis — 限流计数器、JWT 黑名单、刷新令牌
  # -------------------------------------------------------------------
  redis:
    image: redis:7-alpine
    container_name: knowflow-redis
    ports:
      - "6379:6379"
    volumes:
      - ./data/redis:/data
    command: >
      redis-server
      --appendonly yes
      --maxmemory 128mb
      --maxmemory-policy allkeys-lru
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 30s
      timeout: 5s
      retries: 3
    logging:
      driver: "json-file"
      options:
        max-size: "10m"
        max-file: "3"
    restart: unless-stopped

  # -------------------------------------------------------------------
  # Nginx — TLS 终止 + 前端静态资源 + 反向代理
  # -------------------------------------------------------------------
  nginx:
    image: nginx:1.27-alpine
    container_name: knowflow-nginx
    ports:
      - "443:443"
      - "80:80"
    volumes:
      - ./nginx.conf:/etc/nginx/nginx.conf:ro
      - ./frontend/dist:/usr/share/nginx/html:ro
      - ./certs:/etc/nginx/certs:ro
    depends_on:
      gateway:
        condition: service_healthy
    healthcheck:
      test: ["CMD", "wget", "-q", "-O", "-", "http://localhost:80/"]
      interval: 30s
      timeout: 5s
      retries: 3
    logging:
      driver: "json-file"
      options:
        max-size: "10m"
        max-file: "3"
    restart: unless-stopped

  # ===================================================================
  # Prometheus — Phase 3：指标采集（monitoring profile）
  # ===================================================================
  prometheus:
    image: prom/prometheus:v2.55.0
    container_name: knowflow-prometheus
    profiles: ["monitoring"]
    ports:
      - "9090:9090"
    volumes:
      - ./config/prometheus.yml:/etc/prometheus/prometheus.yml:ro
      - ./config/prometheus-alerts.yml:/etc/prometheus/prometheus-alerts.yml:ro
      - ./data/prometheus:/prometheus
    command:
      - '--config.file=/etc/prometheus/prometheus.yml'
      - '--storage.tsdb.path=/prometheus'
      - '--storage.tsdb.retention.time=15d'
    healthcheck:
      test: ["CMD", "wget", "-q", "-O", "-", "http://localhost:9090/-/healthy"]
      interval: 30s
      timeout: 5s
      retries: 3
    deploy:
      resources:
        limits:
          memory: 512M
          cpus: '1.0'
    restart: unless-stopped

  # ===================================================================
  # Grafana — Phase 3：指标可视化（monitoring profile）
  # ===================================================================
  grafana:
    image: grafana/grafana:11.3.0
    container_name: knowflow-grafana
    profiles: ["monitoring"]
    ports:
      - "3000:3000"
    environment:
      - GF_SECURITY_ADMIN_USER=admin
      - GF_SECURITY_ADMIN_PASSWORD=admin
      - GF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH=/etc/grafana/provisioning/dashboards/knowflow-api.json
    volumes:
      - ./data/grafana:/var/lib/grafana
      - ./config/grafana/provisioning/datasources:/etc/grafana/provisioning/datasources:ro
      - ./config/grafana/provisioning/dashboards:/etc/grafana/provisioning/dashboards:ro
    depends_on:
      prometheus:
        condition: service_healthy
    healthcheck:
      test: ["CMD", "wget", "-q", "-O", "-", "http://localhost:3000/api/health"]
      interval: 30s
      timeout: 5s
      retries: 3
    deploy:
      resources:
        limits:
          memory: 256M
          cpus: '0.5'
    restart: unless-stopped

  # ===================================================================
  # Loki — Phase 3：日志聚合存储（monitoring profile）
  # ===================================================================
  loki:
    image: grafana/loki:3.3.0
    container_name: knowflow-loki
    profiles: ["monitoring"]
    ports:
      - "3100:3100"
    volumes:
      - ./config/loki-config.yml:/etc/loki/local-config.yaml:ro
      - ./data/loki:/loki
    command: -config.file=/etc/loki/local-config.yaml
    healthcheck:
      test: ["CMD", "wget", "-q", "-O", "-", "http://localhost:3100/ready"]
      interval: 30s
      timeout: 5s
      retries: 3
    deploy:
      resources:
        limits:
          memory: 256M
          cpus: '0.5'
    restart: unless-stopped

  # ===================================================================
  # Alloy — Phase 3：日志采集代理（monitoring profile，替代 Promtail）
  # ===================================================================
  alloy:
    image: grafana/alloy:v1.5.0
    container_name: knowflow-alloy
    profiles: ["monitoring"]
    volumes:
      - ./config/alloy-config.alloy:/etc/alloy/config.alloy:ro
      - /var/run/docker.sock:/var/run/docker.sock:ro
      - /var/lib/docker/containers:/var/lib/docker/containers:ro
    command: run --server.http.listen-addr=0.0.0.0:12345 /etc/alloy/config.alloy
    depends_on:
      loki:
        condition: service_healthy
    healthcheck:
      test: ["CMD", "wget", "-q", "-O", "-", "http://localhost:12345/-/healthy"]
      interval: 30s
      timeout: 5s
      retries: 3
    restart: unless-stopped
```

使用方式：

```bash
# 仅业务服务
docker compose up -d

# 业务服务 + 监控栈
docker compose --profile monitoring up -d

# 单独停止监控栈（不影响业务）
docker compose --profile monitoring down
```

关键变化 vs 原计划：
- **Alloy 替代 Promtail**（Grafana 官方推荐）
- **Docker Compose profiles** 替代独立 `docker-compose.monitoring.yml`（单一数据源，无 DRY 违规）
- **所有服务有健康检查**（包括 Prometheus、Grafana、Loki、Alloy）
- **所有监控服务有资源限制**（防内存/CPU 耗尽）
- **depends_on 使用 `condition: service_healthy`**（等就绪后再启动下游）
- **PostgreSQL / Redis / Nginx 追加健康检查**
- **Nginx 使用 `wget`**（Nginx Alpine 镜像自带 BusyBox wget，无额外依赖）
- **镜像版本固定**（非 `:latest`）
- **Gateway 健康检查走管理端口 8081**（curl -sf 静默模式）

- [ ] **Step 1: 提交**

```bash
git add docker-compose.yml
git commit -m "feat(phase3): add monitoring services with health checks, resource limits, log rotation, profiles"
```

---

### Task 8: Nginx 日志 stdout + JSON 格式

**Files:**
- Modify: `nginx.conf`

- [ ] **Step 1: 更新 Nginx 配置**

在 `nginx.conf` 的 `http` 块顶部添加 JSON log_format，并修改 access_log 和 error_log 指向 stdout：

```nginx
http {
    include       mime.types;
    default_type  application/octet-stream;

    # JSON 访问日志格式 — 支持 Loki 结构化查询
    log_format json_combined escape=json '{'
        '"timestamp":"$time_iso8601",'
        '"remote_addr":"$remote_addr",'
        '"request":"$request",'
        '"status":$status,'
        '"body_bytes_sent":$body_bytes_sent,'
        '"request_time":$request_time,'
        '"http_referer":"$http_referer",'
        '"http_user_agent":"$http_user_agent",'
        '"http_x_forwarded_for":"$http_x_forwarded_for"'
    '}';

    # 日志输出到 stdout/stderr → Docker 采集 → Alloy → Loki
    access_log /dev/stdout json_combined;
    error_log /dev/stderr warn;

    # ... 其余 server 块保持不变 ...
}
```

关键点：
- `escape=json` — Nginx 内置 JSON 转义，正确处理双引号和特殊字符
- `/dev/stdout` — Docker json-file 驱动自动采集
- `$time_iso8601` — ISO 8601 时间格式，比默认格式更易于 Loki 解析

- [ ] **Step 2: 提交**

```bash
git add nginx.conf
git commit -m "feat(phase3): redirect nginx access/error logs to stdout with JSON format"
```

---

### Task 9: Gateway Dockerfile — 添加 curl

**Files:**
- Modify: `gateway/Dockerfile.gateway`

- [ ] **Step 1: 添加 curl**

在 `RUN addgroup ...` 行之后、`USER gateway` 行之前插入：

```dockerfile
# 健康检查依赖
RUN apk add --no-cache curl
```

完整 Dockerfile 应为：

```dockerfile
FROM eclipse-temurin:17-jre-alpine

WORKDIR /app

# 非 root 用户（安全最佳实践）
RUN addgroup -S gateway && adduser -S gateway -G gateway

# 健康检查依赖
RUN apk add --no-cache curl

USER gateway

COPY target/*.jar app.jar

EXPOSE 8080

ENTRYPOINT ["java", "-jar", "app.jar"]
```

> 注意：管理端口 8081 不需要 EXPOSE — 它只对 Docker 内部网络可访问。

- [ ] **Step 2: 提交**

```bash
git add gateway/Dockerfile.gateway
git commit -m "feat(phase3): add curl to Gateway Dockerfile for health check support"
```

---

### Task 10: .gitignore — 监控数据目录

**Files:**
- Modify: `.gitignore`

- [ ] **Step 1: 追加监控数据目录**

在 `.gitignore` 末尾追加：

```gitignore
# Monitoring data (Phase 3)
data/prometheus/
data/grafana/
data/loki/
```

- [ ] **Step 2: 提交**

```bash
git add .gitignore
git commit -m "chore(phase3): add monitoring data directories to .gitignore"
```

---

### Task 11: 集成验证

- [ ] **Step 1: 构建 + 启动全部服务**

```bash
cd E:\E\projects\pycharm\KnowFlow\gateway
$env:JAVA_HOME = "E:\E\Environment\jdk\jdk17"
mvn clean package -DskipTests
cd ..
docker compose --profile monitoring up -d --build
```

验证所有服务 running：
```bash
docker compose --profile monitoring ps
```
预期显示：fastapi、gateway、nginx、postgres、redis、prometheus、grafana、loki、alloy — 9 个容器全部 `running` 且 `(healthy)`。

- [ ] **Step 2: 验证 Actuator 健康检查（管理端口 8081）**

```bash
# Gateway 内部 — 验证管理端口
docker exec knowflow-gateway curl -s http://localhost:8081/actuator/health | python -m json.tool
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

验证管理端口不对外暴露：
```bash
curl -s http://localhost:8081/actuator/health
```
预期：`Connection refused`（管理端口不映射到宿主机）

- [ ] **Step 3: 验证 Prometheus 指标端点**

```bash
docker exec knowflow-gateway curl -s http://localhost:8081/actuator/prometheus | head -30
```
预期：输出 Prometheus 格式指标行，包含 `jvm_memory_used_bytes`、`http_server_requests_seconds_count` 等。

- [ ] **Step 4: 验证 JSON 日志格式**

```bash
docker logs knowflow-gateway --tail 5 | python -m json.tool
```
预期：每行都是合法 JSON，包含 `@timestamp`、`level`、`logger_name`、`message` 等字段。无 JSON 解析错误。

- [ ] **Step 5: 验证 Prometheus 采集正常**

```bash
# Prometheus Targets 状态
curl -s http://localhost:9090/api/v1/targets | python -m json.tool
```
预期：`knowflow-gateway` job 的 `health` 为 `up`。

验证告警规则加载：
```bash
curl -s http://localhost:9090/api/v1/rules | python -m json.tool
```
预期：包含 `knowflow-gateway` group 的 4 条告警规则。

- [ ] **Step 6: 验证 Grafana 数据源自动加载**

```bash
curl -s -u admin:admin http://localhost:3000/api/datasources | python -m json.tool
```
预期：返回列表中包含 `Prometheus`（type: prometheus）和 `Loki`（type: loki），无需手动配置。

- [ ] **Step 7: 验证 Grafana 仪表盘**

浏览器访问 `http://localhost:3000`
→ 用户名/密码：`admin` / `admin`
→ Dashboards → 查看 `KnowFlow` 文件夹下的仪表盘
→ 指标面板有数据显示（等 1-2 分钟让 Prometheus 采集几轮）

- [ ] **Step 8: 验证 Loki 日志查询**

浏览器：Grafana → Explore → 数据源选 Loki
→ 查询：`{service="gateway"} | json | level_name = "ERROR"`
→ 应看到结构化过滤的错误日志

→ 查询：`{service="nginx"} |= "443"`
→ 应看到 Nginx JSON 格式的访问日志

- [ ] **Step 9: 验证 Alloy 配置**

```bash
docker compose logs alloy | head -20
```
预期：无 ERROR 日志，显示 "finished loading" 或类似成功启动信息。

- [ ] **Step 10: 验证 Docker 健康检查**

```bash
docker compose --profile monitoring ps
```
健康容器 `STATUS` 列应显示 `(healthy)`，无 `(unhealthy)` 或 `(health: starting)`。

- [ ] **Step 11: 验证 Prometheus 配置语法**

```bash
docker exec knowflow-prometheus promtool check config /etc/prometheus/prometheus.yml
```
预期：`SUCCESS`

- [ ] **Step 12: 验证管理端口隔离**

```bash
# 主端口 8080 不暴露 /actuator
curl -s http://localhost:8080/actuator/health
```
预期：`404` 或其他拒绝响应（actuator 在 8081，不在 8080）

- [ ] **Step 13: 验证 Python 零侵入**

```bash
curl -s http://localhost:8000/api/ask \
  -H "Content-Type: application/json" \
  -d '{"question":"verify"}' \
  -w "\nHTTP: %{http_code}\n"
```
预期：202

- [ ] **Step 14: 提交验证记录**

```bash
git commit --allow-empty -m "verify: Phase 3 integration tests passed — 22 verification points, all services healthy"
```

---

### Task 12: 清理

- [ ] **Step 1: 停止并验证重启**

```bash
docker compose --profile monitoring down
docker compose --profile monitoring up -d
# 等 60 秒让所有服务就绪
docker compose --profile monitoring ps
```

9 个容器全部 `running` 且 `(healthy)`。

- [ ] **Step 2: 验证数据持久化**

```bash
curl -k -s -X POST https://localhost/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"test","password":"Test123456"}'
```
预期：200 + Token（PostgreSQL + Redis 数据未丢失）

验证 Prometheus 数据持久化：
```bash
curl -s http://localhost:9090/api/v1/query?query=up | python -m json.tool
```
预期：`knowflow-gateway` 指标包含重启前的历史数据。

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
| **Grafana Alloy** | 日志采集代理（Promtail 的继任者），tail Docker 日志 → 推送 Loki |
| **MeterFilter** | URI 路径归一化，防高基数指标爆炸（Phase 3 唯一的新 Java 代码） |
| **管理端口** | `management.server.port: 8081` — 指标端点与业务端口隔离 |
| **健康检查** | Docker 定期执行 `curl /actuator/health`，不健康就重启 |
| **日志轮转** | `max-size: 50m` + `max-file: 3` → 每个容器最多 150MB 日志 |
| **logstash-logback-encoder** | 安全输出 JSON 日志的 Logback 插件，正确处理转义和堆栈跟踪 |
| **Docker Compose profiles** | `--profile monitoring` 控制监控栈启停，与业务 compose 单一数据源 |

---

## GSTACK REVIEW REPORT

| Review | Trigger | Why | Runs | Status | Findings |
|--------|---------|-----|------|--------|----------|
| Eng Review | `/plan-eng-review` | Architecture & tests (required) | 1 | CLEAR | 18 issues resolved, 0 critical gaps |
| CEO Review | — | Scope & strategy | 0 | — | — |
| Design Review | — | UI/UX gaps | 0 | — | — |
| DX Review | — | Developer experience gaps | 0 | — | — |

**VERDICT:** ENG REVIEW CLEARED — 18 issues resolved across Architecture (6), Code Quality (5), Testing (1), Performance (1), Outside Voice (5). Plan ready for implementation.

**Key decisions applied:**
1. Promtail → Grafana Alloy (log agent)
2. Grafana dashboards → official IDs 4701 (JVM) + 12900 (Spring Boot)
3. logstash-logback-encoder replaces hand-rolled JSON log pattern
4. Nginx logs → stdout (JSON format for structured querying)
5. Separate management port 8081 for Actuator
6. MeterFilter URI normalization (high-cardinality prevention)
7. Docker Compose profiles instead of duplicate compose file
8. Resource limits + Loki retention + health checks on all monitoring services
9. Image versions pinned + health condition depends_on + Grafana provisioning
10. Basic Prometheus alerting rules added
