# KnowFlow Java Gateway 生产级部署方案

Status: Accepted
Last Updated: 2026-07-03
Owner: KnowFlow

---

## 0. 设计目标与范围

### 0.1 核心定位

Java Gateway 是一个**透明网关层**，对现有 Python FastAPI 服务做零侵入包装，补齐生产环境所需的路由、鉴权、限流、监控、配置管理等横切能力。

**硬性原则：**

1. **Python 零改动** — Gateway 宕机时，`python -m uvicorn knowflow.main:app --port 8000` 依然可以独立提供完整 RAG 服务
2. **每阶段可独立验证** — 用 curl 命令验证，不依赖"后面阶段"的组件
3. **配置外部化** — 镜像一次构建，环境差异通过环境变量/配置中心注入

### 0.2 技术栈清单

| 技术 | 职责 | 引入阶段 |
|------|------|---------|
| **Nginx** | TLS 终止、前端静态资源、反向代理 | Phase 1 |
| **Spring Boot 3.2** | 应用框架 | Phase 1 |
| **Spring Cloud Gateway** | API 路由、过滤器链 | Phase 1 |
| **Spring Security** | 认证框架 | Phase 2 |
| **JWT (jjwt)** | 无状态令牌签发与校验 | Phase 2 |
| **PostgreSQL** | 用户数据库（生产级关系数据库） | Phase 2 |
| **Redis** | Token 黑名单、限流计数、刷新令牌 | Phase 2 |
| **Spring Actuator + Micrometer** | 健康检查、JVM 指标、性能埋点 | Phase 3 |
| **Prometheus + Grafana** | 指标采集、可视化仪表盘、告警 | Phase 3 |
| **ELK / Loki + Promtail** | 日志聚合、全文检索、错误追踪 | Phase 3 |
| **Docker Compose** | 本地开发 / 单机部署编排 | Phase 1 |
| **RabbitMQ** | 异步任务队列（长耗时 RAG 任务解耦） | Phase 4 |
| **Kubernetes** | 生产集群编排、自动扩缩容 | Phase 4 |

> **Nacos 暂不引入。** 当前服务数量少（Gateway + FastAPI），Docker DNS 或 K8s Service 足够满足服务发现需求。等服务实例数量明显增加、部署环境复杂后再评估。

### 0.3 开发节奏

```text
Phase 1 (最简通路)     →  Phase 2 (安全加固)        →  Phase 3 (可观测性)       →  Phase 4 (服务治理)
   Nginx+Gateway+FastAPI     +PG+Redis+JWT+RateLimit    +监控+日志+生产化Compose    +RabbitMQ+K8s
```

---

## 1. 总体架构

### 1.1 最终部署拓扑

```text
                         互联网
                           │
                     ┌─────▼─────┐
                     │   Nginx   │  TLS 终结、静态资源、反代入口
                     │   :443    │
                     └─────┬─────┘
                           │
                     ┌─────▼─────┐
                     │  Gateway  │  Spring Cloud Gateway
                     │  :8080    │  路由、JWT 校验、限流、熔断
                     └─────┬─────┘
                           │
              ┌────────────┼────────────────┐
              │            │                │
        ┌─────▼─────┐ ┌────▼────┐   ┌──────▼──────┐
        │PostgreSQL │ │  Redis  │   │ Prometheus  │
        │  :5432    │ │  :6379  │   │ + Grafana   │
        │           │ │         │   │  (Phase 3)  │
        └───────────┘ └─────────┘   └─────────────┘
                           │
                     ┌─────▼─────┐
                     │  FastAPI  │  Python RAG 服务（完全不动）
                     │  :8000    │
                     └───────────┘
```

### 1.2 组件职责速查

| 组件 | 一句话职责 |
|------|-----------|
| Nginx | 解密 HTTPS、托管前端 HTML/CSS/JS、转发 /api/ 到 Gateway |
| Gateway | 匹配路由规则、校验 JWT、限流计数、熔断降级、透传请求 |
| Auth Service | 注册/登录/刷新/登出、签发 JWT、密码加密存储（内置在 Gateway 进程中） |
| PostgreSQL | 持久化用户数据（替代 H2），生产级关系数据库 |
| Redis | 缓存限流计数器、Token 黑名单、刷新令牌白名单 |
| Prometheus + Grafana | 指标采集与可视化：QPS、延迟、错误率、JVM 堆内存（Phase 3） |
| ELK / Loki | 日志聚合：全链路日志搜索、错误追踪、慢请求告警（Phase 3） |
| RabbitMQ | 解耦长耗时 RAG 任务（异步消费、削峰填谷）（Phase 4） |
| Kubernetes | 集群编排：滚动更新、自动扩缩容、自愈（Phase 4） |
| FastAPI | 不做任何改动，收到普通 HTTP 请求，照常返回 |

### 1.3 关键设计决策

**JWT 无状态认证**
Gateway 不存会话，JWT 自包含用户身份。水平扩展时无需共享 Session。JWT 泄露风险通过短有效期（15 分钟）+ 刷新令牌 + 黑名单机制控制。

**SSE 透传**
RAG 事件流通过 `proxy_buffering off` + `proxy_read_timeout 300s` 保证不被 Nginx 截断。Gateway 对此路由不做缓冲处理。

**限流策略：令牌桶**
每用户独立桶，2 token/s 补充速率，30 token 容量。既防止单用户打爆服务，又允许短时间突发（如 SSE 重连）。

---

## 2. Phase 1 — 最简网关通路

### 2.1 目标

一条请求从浏览器发出 → Nginx → Gateway → FastAPI → 原样返回。SSE 事件流正常工作。Python 服务可脱离 Java 层独立运行。

### 2.2 验证标准

```bash
# 1. 发问题，应返回 202 + request_id
curl -k https://localhost/api/ask \
  -H "Content-Type: application/json" \
  -d '{"question":"你好"}'

# 2. 用 request_id 订阅 SSE，应收到持续事件流
curl -k https://localhost/api/ask/<request_id>/events

# 3. Python 直接访问仍可用（证明无侵入）
curl http://localhost:8000/api/ask \
  -H "Content-Type: application/json" \
  -d '{"question":"你好"}'
```

### 2.3 请求链路

```
浏览器 --HTTPS--> Nginx:443 --HTTP--> Gateway:8080 --HTTP--> FastAPI:8000
```

### 2.4 各节点关键配置

#### 2.4.1 Nginx (`nginx.conf`)

```nginx
# =========================================================================
# Nginx 职责（Phase 1）：
#   1. 处理 HTTPS（证书加解密）
#   2. 托管前端静态文件（Vue build 产物）
#   3. 转发 /api/ 到 Gateway
#   4. 对 SSE 长连接特殊处理（关缓冲、长超时）
# =========================================================================

worker_processes auto;           # 自动检测 CPU 核心数
events {
    worker_connections 1024;     # 每个 worker 最大并发连接数
}

http {
    include       mime.types;     # 识别 .html/.js/.css 等文件类型
    default_type  application/octet-stream;

    # ------------------------------------------------------------------
    # 访问日志格式：来源IP + 时间 + 请求行 + 状态码 + 响应大小 + 耗时
    # ------------------------------------------------------------------
    log_format detailed '$remote_addr [$time_local] "$request" '
                       '$status $body_bytes_sent $request_time';
    access_log /var/log/nginx/access.log detailed;

    server {
        listen       443 ssl;
        server_name  knowflow.your-domain.com;   # 部署时替换为实际域名

        # SSL 证书（开发用自签，上线用 Let's Encrypt）
        ssl_certificate     /etc/nginx/certs/fullchain.pem;
        ssl_certificate_key /etc/nginx/certs/privkey.pem;

        # ---------- 前端页面 ----------
        location / {
            root   /usr/share/nginx/html;   # Vue build 产物放这里
            index  index.html;
            # SPA 模式：找不到文件就回退到 index.html，由 Vue Router 接管
            try_files $uri /index.html;
        }

        # ---------- API 转发 ----------
        location /api/ {
            # 转发到 Gateway（gateway = Docker DNS 服务名）
            proxy_pass http://gateway:8080;

            # 传递原始请求信息
            proxy_set_header Host $host;
            proxy_set_header X-Real-IP $remote_addr;
            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto https;

            # SSE 关键配置
            proxy_buffering off;         # 关缓冲：后端有数据立刻发 → 实时事件流
            proxy_read_timeout 300s;     # 两次数据之间最大等待时间（5 分钟）
            proxy_cache off;             # SSE 绝不缓存
        }
    }
}
```

#### 2.4.2 Gateway 路由 (`application.yml`)

```yaml
server:
  port: 8080

spring:
  application:
    name: knowflow-gateway

  cloud:
    gateway:
      routes:
        - id: knowflow-api
          uri: http://fastapi:8000          # Python 服务地址（Docker DNS 解析）
          predicates:
            - Path=/api/**                  # 匹配所有 /api/ 开头的请求
          filters:
            - StripPrefix=0                 # 原样转发，不剥路径前缀

      # CORS：允许前端开发服务器跨域访问（生产环境同域后自然消失）
      globalcors:
        cors-configurations:
          '[/**]':
            allowedOrigins: "*"
            allowedMethods: [GET, POST, OPTIONS]
            allowedHeaders: "*"
            maxAge: 3600

logging:
  level:
    org.springframework.cloud.gateway: DEBUG
    reactor.netty.http.client: DEBUG
```

#### 2.4.3 Gateway 启动类 (`GatewayApplication.java`)

```java
package com.knowflow.gateway;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

/**
 * Spring Boot 启动入口。
 * Phase 1 只需要这一个类 + application.yml 即可跑通路由转发。
 */
@SpringBootApplication
public class GatewayApplication {
    public static void main(String[] args) {
        SpringApplication.run(GatewayApplication.class, args);
    }
}
```

#### 2.4.4 Docker Compose (`docker-compose.yml`)

```yaml
version: "3.8"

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
      - "8000:8000"               # 映射出来，确保可独立访问
    environment:
      - CHATGPT_API_KEY=${CHATGPT_API_KEY}
      - CHATGPT_BASE_URL=${CHATGPT_BASE_URL}
      - DEEPSEEK_API_KEY=${DEEPSEEK_API_KEY}
      - DEEPSEEK_BASE_URL=${DEEPSEEK_BASE_URL}
    volumes:
      - ./knowledge_base:/app/knowledge_base
      - ./configs:/app/configs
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
    depends_on:
      - fastapi
    restart: unless-stopped

  # ===================================================================
  # Nginx — 边缘代理
  # ===================================================================
  nginx:
    image: nginx:alpine
    container_name: knowflow-nginx
    ports:
      - "443:443"
      - "80:80"
    volumes:
      - ./nginx.conf:/etc/nginx/nginx.conf:ro
      - ./frontend/dist:/usr/share/nginx/html:ro
      - ./certs:/etc/nginx/certs:ro
    depends_on:
      - gateway
    restart: unless-stopped
```

### 2.5 Phase 1 新增文件清单

```text
KnowFlow/
├── gateway/                          # 【新建】Java Gateway 项目
│   ├── pom.xml                       #   Maven 依赖声明
│   ├── Dockerfile.gateway            #   Gateway 镜像构建
│   └── src/main/
│       ├── java/knowflow/gateway/
│       │   └── GatewayApplication.java   # Spring Boot 启动类
│       └── resources/
│           └── application.yml       #   Gateway 路由配置
│
├── Dockerfile.python                 # 【新建】Python 服务镜像
├── docker-compose.yml                # 【新建】一键启动编排
├── nginx.conf                        # 【新建】Nginx 配置
└── certs/                            # 【新建】SSL 证书目录
    ├── fullchain.pem                 #   公钥证书
    └── privkey.pem                   #   私钥（.gitignore 必须排除）
```

### 2.6 Phase 1 关键概念速查

| 概念 | 一句话解释 |
|------|-----------|
| **TLS/SSL 证书** | 浏览器信任链的凭证。开发阶段用 OpenSSL 自签证书（浏览器会告警，curl -k 可跳过），上线后用 Let's Encrypt 免费证书 |
| **反向代理** | Nginx 接收浏览器请求，转发给后面的 Gateway。浏览器不知道 Gateway 的存在 |
| **SPA 模式** | 前端所有 URL 路径都由 `index.html` + Vue Router 在浏览器端解析。Nginx 只需要把所有路径回退到 `index.html` |
| **SSE** | Server-Sent Events，HTTP 长连接，服务器持续向客户端推送事件。大忌是中间代理缓冲数据 |
| **Docker DNS** | Docker Compose 内部，服务名自动解析为容器 IP。`proxy_pass http://gateway:8080` 中的 `gateway` 就是这样解析的 |

---

## 3. Phase 2 — 认证鉴权 + 限流 + Redis

### 3.1 目标

在 Phase 1 通路基础上，加入用户认证（注册/登录/令牌刷新/登出）和接口保护（JWT 校验 + 令牌桶限流）。未认证用户无法访问 `/api/ask/**`，已认证用户的请求频率受控。

### 3.2 验证标准

```bash
# 1. 注册新用户
curl -k https://localhost/api/auth/register \
  -H "Content-Type: application/json" \
  -d '{"username":"test","password":"Test123456"}'
# → 应返回 access_token + refresh_token

# 2. 不带 Token 访问 API → 应返回 401
curl -k https://localhost/api/ask \
  -H "Content-Type: application/json" \
  -d '{"question":"你好"}'
# → {"error":"unauthorized","message":"Missing or invalid Authorization header"}

# 3. 带 Token 访问 API → 正常返回
curl -k https://localhost/api/ask \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <access_token>" \
  -d '{"question":"你好"}'
# → 202 + request_id

# 4. 频繁请求 → 应收到 429
for i in {1..40}; do
  curl -k https://localhost/api/ask \
    -H "Authorization: Bearer <access_token>" \
    -d '{"question":"test"}' -w "\n%{http_code}\n" 2>/dev/null
done
# → 前面部分返回 202，后面返回 429 (Too Many Requests)

# 5. 登出后旧 Token 失效
curl -k https://localhost/api/auth/logout \
  -H "Authorization: Bearer <access_token>" \
  -H "Content-Type: application/json" \
  -d '{"refreshToken":"<refresh_token>"}'
# → 再用同一个 access_token 调 /api/ask → 应返回 401
```

### 3.3 Phase 2 请求链路

```text
浏览器
   │
   │  POST /api/auth/login {username, password}
   ▼
Nginx → Gateway → Auth Service → 签发 JWT → 返回 Token
   │
   │  后续请求带 Header: Authorization: Bearer <JWT>
   ▼
Nginx → Gateway
          │
          ├─ ① 提取 JWT → 校验签名 → 解析 userId
          ├─ ② 查 Redis 黑名单 → Token 已失效？→ 401
          ├─ ③ 查 Redis 限流计数 → 超限？→ 429
          └─ ④ 全部通过 → 注入 X-User-Id 请求头 → 转发 FastAPI
```

### 3.4 核心概念理解

#### JWT (JSON Web Token)

```text
JWT 结构：Header.Payload.Signature

  eyJhbGciOiJIUzI1NiJ9.eyJ1c2VySWQiOiIxMjMifQ.4m2-xyzabc
  │      头部       │      载荷     │    签名    │

  头部：  {"alg": "HS256"}          — 签名算法
  载荷：  {"sub": "123", "iat":..., "exp":...}  — 用户ID + 过期时间（不存密码）
  签名：  HMACSHA256(头部+"."+载荷, 密钥)   — 防篡改哈希

  关键特性：
  - 无状态校验：Gateway 凭密钥就能验证令牌真假，不需要查数据库
  - 自包含身份：Token 携带 userId，Gateway 解析后直接使用
  - 泄露窗口小：15 分钟过期 + 登出即加入黑名单
```

#### Redis 的三个角色

| 角色 | 场景 | 实现 |
|------|------|------|
| **Token 黑名单** | 用户登出 / 管理员封禁 | `SET blacklist:token:<jwtId> "revoked" EX <剩余有效期>` |
| **限流计数器** | 每用户每分钟 N 次请求 | 令牌桶 key=`rate:user:<userId>`，基于 Redis 原子操作 |
| **刷新令牌** | access_token 过期后换取新 token | `SET refresh:<refreshToken> <userId> EX 604800`（7天） |

#### 令牌桶算法

```text
比喻：一个水桶，容量 30 个令牌，每 0.5 秒自动补充 1 个令牌。

  时间 0s：桶满（30 个令牌）
  用户连续发 40 个请求：
    前 30 个 → 消耗令牌 → 通过
    第 31-40 个 → 桶空 → 返回 429 (Too Many Requests)
  过了 0.5s → 补充 1 个 → 又能发 1 个 → 平滑恢复

  比"每分钟重置计数器"更平滑：不会出现第 59 秒和第 1 秒各 30 个都成功的漏洞。
```

### 3.5 关键配置

#### 3.5.1 Maven 依赖 (`pom.xml`)

```xml
<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0"
         xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
         xsi:schemaLocation="http://maven.apache.org/POM/4.0.0
         https://maven.apache.org/xsd/maven-4.0.0.xsd">

    <modelVersion>4.0.0</modelVersion>

    <!-- Maven 项目坐标：组名 + 项目名 + 版本号 -->
    <groupId>com.knowflow</groupId>
    <artifactId>knowflow-gateway</artifactId>
    <version>1.0.0</version>
    <packaging>jar</packaging>

    <!-- 继承 Spring Boot 3.2 父 POM（统一版本管理） -->
    <parent>
        <groupId>org.springframework.boot</groupId>
        <artifactId>spring-boot-starter-parent</artifactId>
        <version>3.2.0</version>
    </parent>

    <properties>
        <java.version>17</java.version>
        <spring-cloud.version>2023.0.0</spring-cloud.version>
    </properties>

    <dependencies>
        <!-- Gateway：核心路由 + 过滤器链 + Netty 异步 HTTP -->
        <dependency>
            <groupId>org.springframework.cloud</groupId>
            <artifactId>spring-cloud-starter-gateway</artifactId>
        </dependency>

        <!-- Spring Security + OAuth2 Resource Server：JWT 校验 -->
        <dependency>
            <groupId>org.springframework.boot</groupId>
            <artifactId>spring-boot-starter-security</artifactId>
        </dependency>
        <dependency>
            <groupId>org.springframework.boot</groupId>
            <artifactId>spring-boot-starter-oauth2-resource-server</artifactId>
        </dependency>

        <!-- Reactive Redis：异步非阻塞 Redis 操作（不阻塞 Netty IO 线程） -->
        <dependency>
            <groupId>org.springframework.boot</groupId>
            <artifactId>spring-boot-starter-data-redis-reactive</artifactId>
        </dependency>

        <!-- JPA + PostgreSQL：用户数据持久化 -->
        <dependency>
            <groupId>org.springframework.boot</groupId>
            <artifactId>spring-boot-starter-data-jpa</artifactId>
        </dependency>
        <dependency>
            <groupId>org.postgresql</groupId>
            <artifactId>postgresql</artifactId>
            <scope>runtime</scope>
        </dependency>

        <!-- jjwt：JWT 签发、解析、校验 -->
        <dependency>
            <groupId>io.jsonwebtoken</groupId>
            <artifactId>jjwt-api</artifactId>
            <version>0.12.3</version>
        </dependency>
        <dependency>
            <groupId>io.jsonwebtoken</groupId>
            <artifactId>jjwt-impl</artifactId>
            <version>0.12.3</version>
            <scope>runtime</scope>
        </dependency>
        <dependency>
            <groupId>io.jsonwebtoken</groupId>
            <artifactId>jjwt-jackson</artifactId>
            <version>0.12.3</version>
            <scope>runtime</scope>
        </dependency>

        <!-- Lombok：减少样板代码（@Data/@Builder/@Slf4j）-->
        <dependency>
            <groupId>org.projectlombok</groupId>
            <artifactId>lombok</artifactId>
            <optional>true</optional>
        </dependency>
    </dependencies>

    <dependencyManagement>
        <dependencies>
            <dependency>
                <groupId>org.springframework.cloud</groupId>
                <artifactId>spring-cloud-dependencies</artifactId>
                <version>${spring-cloud.version}</version>
                <type>pom</type>
                <scope>import</scope>
            </dependency>
        </dependencies>
    </dependencyManagement>

    <build>
        <plugins>
            <plugin>
                <groupId>org.springframework.boot</groupId>
                <artifactId>spring-boot-maven-plugin</artifactId>
                <configuration>
                    <excludes>
                        <exclude>
                            <groupId>org.projectlombok</groupId>
                            <artifactId>lombok</artifactId>
                        </exclude>
                    </excludes>
                </configuration>
            </plugin>
        </plugins>
    </build>
</project>
```

#### 3.5.2 完整配置文件 (`application.yml`)

```yaml
# =======================================================================
# Phase 2 application.yml
# 在 Phase 1 基础上新增：JWT、Redis、数据库、限流配置
# =======================================================================

server:
  port: 8080

spring:
  application:
    name: knowflow-gateway

  # =====================================================================
  # Redis 连接
  # =====================================================================
  data:
    redis:
      host: redis                           # Docker Compose 服务名
      port: 6379
      password:                             # 开发无密码，生产必须设
      timeout: 3000ms
      lettuce:
        pool:
          max-active: 20
          max-idle: 5
          min-idle: 2

  # =====================================================================
  # PostgreSQL 数据库（用户表存储）
  # =====================================================================
  datasource:
    url: jdbc:postgresql://postgres:5432/knowflow    # Docker Compose 服务名 + 库名
    driver-class-name: org.postgresql.Driver
    username: ${DB_USERNAME:knowflow}                # 通过环境变量注入
    password: ${DB_PASSWORD:change-me}               # 生产环境必须通过环境变量覆盖
  jpa:
    hibernate:
      ddl-auto: update            # 自动创建/更新表（开发模式，生产改为 validate）
    show-sql: false
    database-platform: org.hibernate.dialect.PostgreSQLDialect

  # =====================================================================
  # Gateway 路由
  # =====================================================================
  cloud:
    gateway:
      routes:
        # --- 受保护 API 路由 ---
        - id: knowflow-api
          uri: http://fastapi:8000
          predicates:
            - Path=/api/ask/**

      # 注意：/api/auth/** 不在此定义路由
      # AuthController 是 @RestController，由 Gateway 内嵌的 WebFlux 容器直接处理，
      # 不经 Gateway 路由引擎。未匹配到路由的请求自动回退到 WebFlux Handler。

      # --- 默认过滤器：对所有路由生效 ---
      default-filters:
        # 请求限流（令牌桶算法）
        - name: RequestRateLimiter
          args:
            redis-rate-limiter.replenishRate: 2     # 每秒补充 2 个令牌
            redis-rate-limiter.burstCapacity: 30     # 桶最大容量
            redis-rate-limiter.requestedTokens: 1    # 每次请求消耗 1 个
            key-resolver: "#{@userOrIpKeyResolver}"  # 按 userId > IP 识别请求者

      globalcors:
        cors-configurations:
          '[/**]':
            allowedOrigins: "*"
            allowedMethods: [GET, POST, OPTIONS]
            allowedHeaders: "*"
            maxAge: 3600

# =======================================================================
# JWT 配置（自定义，非 Spring 内置）
# =======================================================================
app:
  jwt:
    # 签名密钥：HMAC-SHA256 要求 ≥ 32 字节
    # 优先级：环境变量 JWT_SECRET > 文件中的默认值
    secret: ${JWT_SECRET:change-me-to-a-random-string-at-least-32-characters}
    access-token-expiration: 900000          #  15 分钟 (毫秒)
    refresh-token-expiration: 604800000      #   7 天

# =======================================================================
# 日志
# =======================================================================
logging:
  level:
    com.knowflow.gateway: DEBUG
    org.springframework.security: INFO
```

#### 3.5.3 JwtUtil 核心逻辑 (`JwtUtil.java`)

```java
package com.knowflow.gateway.auth;

import io.jsonwebtoken.*;
import io.jsonwebtoken.security.Keys;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import javax.crypto.SecretKey;
import java.nio.charset.StandardCharsets;
import java.util.Date;
import java.util.UUID;

/**
 * JWT 工具类：签发、校验、解析。
 *
 * 三个核心方法：
 *   generateAccessToken(userId)  → 签一个新的 15 分钟访问令牌
 *   validateToken(token)         → 校验签名和过期，返回 true/false
 *   getUserIdFromToken(token)    → 从令牌载荷中提取用户 ID
 */
@Component
public class JwtUtil {

    private final SecretKey secretKey;

    public JwtUtil(@Value("${app.jwt.secret}") String secret) {
        // 把字符串密钥转为 HMAC 密钥对象
        this.secretKey = Keys.hmacShaKeyFor(secret.getBytes(StandardCharsets.UTF_8));
    }

    @Value("${app.jwt.access-token-expiration}")
    private long accessTokenExpiration;

    @Value("${app.jwt.refresh-token-expiration}")
    private long refreshTokenExpiration;

    /**
     * 签发访问令牌。
     *
     * 载荷内容：
     *   sub (subject)  = 用户 ID
     *   jti (JWT ID)   = 令牌唯一标识（用于登出时加入黑名单）
     *   iat (issuedAt)  = 签发时间
     *   exp (expiration) = 过期时间
     */
    public String generateAccessToken(Long userId) {
        Date now = new Date();
        return Jwts.builder()
            .subject(userId.toString())
            .id(UUID.randomUUID().toString())   // 唯一 JWT ID
            .issuedAt(now)
            .expiration(new Date(now.getTime() + accessTokenExpiration))
            .signWith(secretKey)
            .compact();
    }

    /** 签发刷新令牌（比访问令牌有效期长得多） */
    public String generateRefreshToken(Long userId) {
        Date now = new Date();
        return Jwts.builder()
            .subject(userId.toString())
            .id(UUID.randomUUID().toString())
            .issuedAt(now)
            .expiration(new Date(now.getTime() + refreshTokenExpiration))
            .signWith(secretKey)
            .compact();
    }

    /** 从令牌中提取 userId */
    public Long getUserIdFromToken(String token) {
        return Long.parseLong(parseClaims(token).getSubject());
    }

    /** 从令牌中提取 JWT ID */
    public String getTokenId(String token) {
        return parseClaims(token).getId();
    }

    /** 校验令牌：签名正确 + 未过期 → true，否则 → false */
    public boolean validateToken(String token) {
        try {
            parseClaims(token);
            return true;
        } catch (JwtException e) {
            // JwtException 涵盖：过期、签名错误、格式错误
            return false;
        }
    }

    /** 解析并校验 JWT，返回载荷 Claims */
    private Claims parseClaims(String token) {
        return Jwts.parser()
            .verifyWith(secretKey)
            .build()
            .parseSignedClaims(token)
            .getPayload();
    }
}
```

#### 3.5.4 JWT 鉴权过滤器 (`JwtAuthFilter.java`)

```java
package com.knowflow.gateway.filter;

import com.knowflow.gateway.auth.JwtUtil;
import lombok.extern.slf4j.Slf4j;
import org.springframework.cloud.gateway.filter.GatewayFilterChain;
import org.springframework.cloud.gateway.filter.GlobalFilter;
import org.springframework.core.Ordered;
import org.springframework.data.redis.core.ReactiveRedisTemplate;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.server.ServerWebExchange;
import reactor.core.publisher.Mono;
import java.util.List;

/**
 * JWT 鉴权全局过滤器。
 *
 * 过滤逻辑：
 *   1. 请求路径在白名单？（/api/auth/**、/api/health） → 放行
 *   2. Authorization: Bearer <token> 存在？ → 不存在 → 401
 *   3. Token 的签名正确且未过期？ → 不合法 → 401
 *   4. Token 的 jti 在 Redis 黑名单中？ → 是 → 401
 *   5. 全部通过 → 注入 X-User-Id 请求头 → 放行
 *
 * 为什么用 ReactiveRedisTemplate 而不是同步 RedisTemplate？
 *   Gateway 底层是 Netty（异步事件驱动），用同步会阻塞 IO 线程，
 *   Reactive 方式不阻塞，保持高并发能力。
 */
@Slf4j
@Component
public class JwtAuthFilter implements GlobalFilter, Ordered {

    private static final List<String> PUBLIC_PATHS = List.of(
        "/api/auth/login",       // 登录
        "/api/auth/register",    // 注册
        "/api/auth/refresh",     // 刷新令牌
        "/api/health"            // 健康检查
    );

    private final JwtUtil jwtUtil;
    private final ReactiveRedisTemplate<String, String> redisTemplate;

    public JwtAuthFilter(JwtUtil jwtUtil,
                         ReactiveRedisTemplate<String, String> redisTemplate) {
        this.jwtUtil = jwtUtil;
        this.redisTemplate = redisTemplate;
    }

    @Override
    public Mono<Void> filter(ServerWebExchange exchange, GatewayFilterChain chain) {

        String path = exchange.getRequest().getURI().getPath();

        // ① 白名单 → 放行
        if (isPublicPath(path)) {
            return chain.filter(exchange);
        }

        // ② 提取 Authorization 头
        String authHeader = exchange.getRequest()
            .getHeaders().getFirst(HttpHeaders.AUTHORIZATION);
        if (authHeader == null || !authHeader.startsWith("Bearer ")) {
            log.warn("Missing Authorization header: {}", path);
            return respond401(exchange, "Missing or invalid Authorization header");
        }

        String token = authHeader.substring(7);  // 去掉 "Bearer " 前缀

        // ③ 校验签名 + 过期
        if (!jwtUtil.validateToken(token)) {
            log.warn("Invalid/expired JWT: {}", path);
            return respond401(exchange, "Invalid or expired token");
        }

        // ④ 检查黑名单
        String tokenId = jwtUtil.getTokenId(token);
        String blacklistKey = "blacklist:token:" + tokenId;

        return redisTemplate.hasKey(blacklistKey)
            .flatMap(isBlacklisted -> {
                if (Boolean.TRUE.equals(isBlacklisted)) {
                    log.warn("Token in blacklist: {}", tokenId);
                    return respond401(exchange, "Token has been revoked");
                }

                // ⑤ 注入 userId → 放行
                Long userId = jwtUtil.getUserIdFromToken(token);
                exchange = exchange.mutate()
                    .request(r -> r.header("X-User-Id", userId.toString()))
                    .build();

                log.debug("Auth OK: userId={}, path={}", userId, path);
                return chain.filter(exchange);
            });
    }

    /** 判断路径是否在白名单（需要精确匹配） */
    private boolean isPublicPath(String path) {
        return PUBLIC_PATHS.stream().anyMatch(path::equals);
    }

    /** 返回 401 + JSON 错误体 */
    private Mono<Void> respond401(ServerWebExchange exchange, String message) {
        exchange.getResponse().setStatusCode(HttpStatus.UNAUTHORIZED);
        exchange.getResponse().getHeaders().setContentType(MediaType.APPLICATION_JSON);
        String body = String.format(
            "{\"error\":\"unauthorized\",\"message\":\"%s\"}", message
        );
        byte[] bytes = body.getBytes(java.nio.charset.StandardCharsets.UTF_8);
        return exchange.getResponse().writeWith(
            Mono.fromSupplier(() -> exchange.getResponse().bufferFactory().wrap(bytes))
        );
    }

    /**
     * 过滤器执行顺序：-1 = 早于 Spring Security 内置过滤器
     * 数字越小越先执行
     */
    @Override
    public int getOrder() {
        return -1;
    }
}
```

#### 3.5.5 限流 Key 解析器 (`RateLimitKeyResolver.java`)

```java
package com.knowflow.gateway.filter;

import org.springframework.cloud.gateway.filter.ratelimit.KeyResolver;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import reactor.core.publisher.Mono;

/**
 * 限流 Key 解析器。
 *
 * 策略：优先用 userId（从请求头 X-User-Id 取，由 JwtAuthFilter 注入），
 *       如果没有（白名单路径未注入），退而用客户端 IP。
 *
 * 效果：每个认证用户拥有独立的令牌桶，彼此隔离，不会被其他用户挤占配额。
 */
@Configuration
public class RateLimitKeyResolver {

    @Bean
    public KeyResolver userOrIpKeyResolver() {
        return exchange -> {
            // JwtAuthFilter 鉴权通过后会注入 X-User-Id
            String userId = exchange.getRequest().getHeaders()
                .getFirst("X-User-Id");
            if (userId != null) {
                return Mono.just("rate:user:" + userId);
            }
            // 未认证用户按 IP 限流
            String ip = exchange.getRequest().getRemoteAddress()
                .getAddress().getHostAddress();
            return Mono.just("rate:ip:" + ip);
        };
    }
}
```

#### 3.5.6 安全配置 (`SecurityConfig.java`)

```java
package com.knowflow.gateway.config;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.security.config.annotation.web.reactive.EnableWebFluxSecurity;
import org.springframework.security.config.web.server.ServerHttpSecurity;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.security.web.server.SecurityWebFilterChain;

/**
 * Spring Security 配置。
 *
 * 关键决策：禁用 CSRF（因为用 JWT 无状态认证，不存在 CSRF 风险）
 *          禁用 formLogin/httpBasic（用 JWT 代替传统登录方式）
 */
@Configuration
@EnableWebFluxSecurity
public class SecurityConfig {

    @Bean
    public SecurityWebFilterChain securityFilterChain(ServerHttpSecurity http) {
        return http
            .csrf(csrf -> csrf.disable())          // JWT 无状态，不需要 CSRF
            .formLogin(form -> form.disable())      // 不用表单登录
            .httpBasic(basic -> basic.disable())    // 不用 Basic Auth
            .authorizeExchange(auth -> auth
                .anyExchange().permitAll()          // 鉴权交给 JwtAuthFilter
            )
            .build();
    }

    /**
     * 密码编码器：BCrypt 单向哈希。
     * BCrypt 自带盐值 + 可调节计算强度（cost=10），防止彩虹表攻击。
     */
    @Bean
    public PasswordEncoder passwordEncoder() {
        return new BCryptPasswordEncoder();
    }
}
```

### 3.6 Phase 2 新增文件清单

```text
gateway/src/main/java/knowflow/gateway/
├── auth/
│   ├── AuthController.java          # 注册/登录/刷新/登出 REST 接口
│   ├── AuthService.java             # 认证业务逻辑
│   ├── JwtUtil.java                 # JWT 签发/校验/解析
│   ├── UserEntity.java              # 用户 JPA 实体（id, username, passwordHash, role）
│   ├── UserRepository.java          # 用户数据访问接口
│   └── dto/
│       ├── LoginRequest.java        # {username, password}
│       ├── RegisterRequest.java     # {username, password}
│       ├── RefreshRequest.java      # {refreshToken}
│       └── AuthResponse.java        # {accessToken, refreshToken, tokenType, expiresIn}
├── filter/
│   ├── JwtAuthFilter.java           # JWT 鉴权全局过滤器
│   └── RateLimitKeyResolver.java    # 限流 Key 策略（用户 > IP）
└── config/
    ├── RedisConfig.java             # Redis 序列化配置
    └── SecurityConfig.java          # Spring Security 配置
```

### 3.7 Phase 2 Docker Compose 更新

```yaml
version: "3.8"

services:
  fastapi:
    # ... 不变 ...

  gateway:
    build:
      context: ./gateway
      dockerfile: Dockerfile.gateway
    container_name: knowflow-gateway
    ports:
      - "8080:8080"
    depends_on:
      - fastapi
      - postgres                    # 【新增依赖】
      - redis                       # 【新增依赖】
    environment:
      - JWT_SECRET=${JWT_SECRET}    # 【新增】密钥从环境变量注入
      - DB_USERNAME=${DB_USERNAME}
      - DB_PASSWORD=${DB_PASSWORD}
      - REDIS_HOST=redis
    restart: unless-stopped

  # =====================================================================
  # PostgreSQL — Phase 2 新增（替代 H2）
  # =====================================================================
  postgres:
    image: postgres:16-alpine
    container_name: knowflow-postgres
    ports:
      - "5432:5432"                 # 映射出来方便调试
    environment:
      POSTGRES_USER: ${DB_USERNAME:-knowflow}
      POSTGRES_PASSWORD: ${DB_PASSWORD:-change-me}
      POSTGRES_DB: knowflow
    volumes:
      - ./data/postgres:/var/lib/postgresql/data  # 数据持久化到宿主机
    restart: unless-stopped

  # =====================================================================
  # Redis — Phase 2 新增
  # =====================================================================
  redis:
    image: redis:7-alpine
    container_name: knowflow-redis
    ports:
      - "6379:6379"
    volumes:
      - ./data/redis:/data          # AOF 持久化到宿主机
    command: >
      redis-server
      --appendonly yes
      --maxmemory 128mb
      --maxmemory-policy allkeys-lru  # 内存满后淘汰最久没用过的 key
    restart: unless-stopped

  nginx:
    # ... 不变 ...
```

### 3.8 Phase 2 关键概念速查

| 概念 | 一句话解释 |
|------|-----------|
| **BCrypt** | 单向密码哈希算法。相同密码每次加密结果不同（内置随机盐），数据库泄露也无法倒推出密码 |
| **JWT 黑名单** | 用户登出后，Token 虽未过期但被标记为失效。Redis key=`blacklist:token:<jwtId>`，TTL=令牌剩余有效期 |
| **Reactive 编程** | Gateway 用 Netty 异步 IO。Reactive 方式调 Redis 不阻塞工作线程，保持高并发 |
| **令牌桶 vs 固定窗口** | 固定窗口存在"窗口边界突发"漏洞；令牌桶平滑补充，天然削峰 |
| **全局过滤器 (GlobalFilter)** | Gateway 的扩展点：所有路由的请求都会经过。Order 值控制执行顺序 |
| **为什么 Phase 2 直接用 PostgreSQL** | 避免 H2→PG 的数据库迁移。加一个 PG 容器只是一行配置，但省掉了后续数据迁移的麻烦 |

---

## 4. Phase 3 — 可观测性 + 生产级 Docker Compose

### 4.1 目标

在 Phase 2 安全完好的基础上，补充监控、日志、告警三大可观测性能力。同时将 Docker Compose 提升到单机生产标准：资源限制、健康检查、持久化策略。**先知道系统是否健康，再考虑上 K8s。**

### 4.2 验证标准

```bash
# 1. Grafana 仪表盘可见（访问 http://localhost:3000）
#    → 看到 Gateway 的 QPS、P99 延迟、错误率、JVM 堆内存

# 2. 健康检查端点正常
curl http://localhost:8080/actuator/health
# → {"status":"UP","components":{"db":{"status":"UP"},"redis":{"status":"UP"}}}

# 3. Prometheus 指标端点可访问
curl http://localhost:8080/actuator/prometheus
# → 输出 http_server_requests_seconds_count、jvm_memory_used_bytes 等标准指标

# 4. 日志可全文搜索
#    → 在 Kibana / Grafana Loki 中搜索 "JwtAuthFilter" 能看到鉴权日志
#    → 搜索 "ERROR" 能看到所有错误，含完整堆栈

# 5. 所有容器配置了内存/CPU 限制
docker stats
# → 各容器内存使用在限制范围内

# 6. 数据持久化验证
docker compose down && docker compose up -d
# → PostgreSQL 用户数据、Redis 黑名单、知识库文档均未丢失
```

### 4.3 Phase 3 架构拓扑

```text
                     ┌───────────────────────────────────────┐
                     │       Docker Compose (单机生产)         │
                     │                                        │
  互联网 ──────────▶ │  ┌─────────┐                           │
                     │  │  Nginx  │ :443                      │
                     │  └────┬────┘                           │
                     │       │                                │
                     │  ┌────▼────┐                           │
                     │  │ Gateway │ :8080                     │
                     │  │+Actuator│ ← 暴露 /actuator/prometheus│
                     │  └────┬────┘                           │
                     │       │                                │
                     │  ┌────┼─────────────────┐              │
                     │  │    │                 │              │
                     │  ▼    ▼                 ▼              │
                     │ ┌──────┐ ┌──────┐ ┌──────────┐        │
                     │ │  PG  │ │Redis │ │Prometheus│        │
                     │ │ :5432│ │:6379 │ │  :9090   │        │
                     │ └──────┘ └──────┘ └────┬─────┘        │
                     │                        │               │
                     │                  ┌─────▼─────┐         │
                     │                  │  Grafana  │ :3000   │
                     │                  │ (仪表盘)   │         │
                     │                  └───────────┘         │
                     │       │                                │
                     │  ┌────▼───┐                            │
                     │  │ FastAPI│ :8000                      │
                     │  └────────┘                            │
                     │                                        │
                     │  ┌──────────┐  ┌──────────────┐        │
                     │  │ Loki     │  │ Promtail     │        │
                     │  │ :3100    │  │ (日志采集)    │        │
                     │  └──────────┘  └──────────────┘        │
                     └───────────────────────────────────────┘
```

### 4.4 各组件角色详解

#### 4.4.1 Spring Actuator + Micrometer — 指标暴露

```text
Actuator 是 Spring Boot 内置的可观测性模块，提供：
  /actuator/health        → 依赖组件健康状态（DB、Redis、磁盘空间）
  /actuator/prometheus    → Prometheus 格式的指标端点
  /actuator/metrics       → JVM 指标、HTTP 请求指标详表

Micrometer 是指标门面，兼容多种监控后端（Prometheus、Datadog、New Relic）。
Gateway 无需修改业务代码，只需引入依赖 + 配置即可自动采集：

自动采集的指标（无需手动埋点）：
  http_server_requests_seconds_count   →  请求总数
  http_server_requests_seconds_sum     →  请求总耗时
  jvm_memory_used_bytes               →  JVM 堆内存使用
  jvm_gc_pause_seconds                →  GC 停顿时间
  spring_cloud_gateway_requests_*     →  Gateway 路由级别的请求统计

关键配置变更（application.yml）：
  management.endpoints.web.exposure.include: health,prometheus,metrics
  management.metrics.export.prometheus.enabled: true
```

#### 4.4.2 Prometheus + Grafana — 采集与可视化

```text
Prometheus：定时拉取 Gateway 的 /actuator/prometheus 端点，存储时序数据。
Grafana：连接 Prometheus 数据源，提供可视化仪表盘。

Phase 3 交付：
  - prometheus.yml：Prometheus 采集配置（定义要抓取哪些 target）
  - grafana-dashboards/：预配置的仪表盘 JSON（JVM 概览 + Gateway QPS + RAG 延迟分布）
  - 告警规则：P99 延迟 > 10s 持续 5 分钟 → Grafana Alert → 邮件/钉钉通知

为什么 Prometheus 在 Phase 3 而不是 Phase 4？
  - K8s 环境里 Prometheus 几乎是标配，单机先跑通采集逻辑，
    上 K8s 时只需改 target 地址，零代码变更。
```

#### 4.4.3 Loki + Promtail — 日志聚合

```text
日志方案：Promtail 采集 Docker 容器的 stdout → Loki 存储 → Grafana 查询。

  传统 ELK（Elasticsearch + Logstash + Kibana）：功能全但重，运维成本高
  Loki + Promtail：轻量（Go 单二进制），和 Grafana 同一套 UI，适合中小规模

链路（一条 ERROR 日志的旅行）：
  Gateway 输出到 stdout
    → Docker JSON File logging driver
      → Promtail 监听容器日志文件
        → Loki 索引存储（仅索引 label，不索引全文，省资源）
          → Grafana Loki 面板：查询 {container="gateway"} |= "ERROR"

关键：Gateway 日志格式改为 JSON（方便 Loki 结构化检索）
  logging.pattern.console: '{"timestamp":"%d","level":"%p","logger":"%c","message":"%m"}%n'
```

#### 4.4.4 Docker Compose 生产化

在 Phase 1/2 的 docker-compose.yml 基础上，Phase 3 做以下加固：

```yaml
# 各容器统一添加的资源限制与健康检查示例
services:
  gateway:
    # ... 原有配置 ...
    healthcheck:                          # Docker 级健康检查（compose v3.8+ 支持）
      test: ["CMD", "curl", "-f", "http://localhost:8080/actuator/health"]
      interval: 30s
      timeout: 5s
      retries: 3
    deploy:                              # 资源限制（仅 swarm 模式，用 v2 语法时放外面）
      resources:
        limits:
          memory: "512m"
          cpus: "1.0"
    logging:                             # 日志轮转（防止磁盘写满）
      driver: "json-file"
      options:
        max-size: "50m"
        max-file: "3"

  fastapi:
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8000/api/health"]
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 60s                 # 启动宽限期（留给 ONNX 模型加载）

  postgres:
    deploy:
      resources:
        limits:
          memory: "256m"
    logging:
      driver: "json-file"
      options:
        max-size: "10m"
        max-file: "3"
```

### 4.5 Phase 3 新增文件清单

```text
gateway/src/main/resources/
└── application.yml                  # 更新：添加 management + logging JSON

config/
├── prometheus.yml                   # Prometheus 采集配置
├── grafana-dashboards/
│   ├── jvm-overview.json            # JVM 内存/GC/线程仪表盘
│   └── gateway-api.json             # API QPS/延迟/错误率仪表盘
└── loki-config.yml                  # Loki 配置（保留时间、存储路径）

docker-compose.yml                   # 更新：加监控服务 + 资源限制 + 健康检查
docker-compose.monitoring.yml        # 监控栈独立 compose（可选拆分）
```

### 4.6 Phase 3 关键概念速查

| 概念 | 一句话解释 |
|------|-----------|
| **可观测性三支柱** | Metrics（指标）+ Logs（日志）+ Traces（链路追踪）。Phase 3 覆盖前两个；Traces 由 Phoenix 负责 |
| **Actuator** | Spring Boot 内置探针，暴露 /actuator/health 和 /actuator/prometheus 等端点 |
| **Micrometer** | 指标门面。业务代码只写 Micrometer API，切换 Prometheus→Datadog 不用改代码 |
| **Prometheus** | 时序数据库，Pull 模式采集指标（主动去拉 /actuator/prometheus），K8s 事实标准 |
| **Grafana** | 可视化平台。对接 Prometheus + Loki，一套 UI 看指标和日志 |
| **Loki** | Grafana 出品的日志聚合。和 Prometheus 同样的 label 体系，轻量运维 |
| **Promtail** | Loki 的日志采集代理。tail Docker 日志 → 推给 Loki |

---

## 5. Phase 4 — RabbitMQ 异步任务 + Kubernetes 集群

### 5.1 目标

在 Phase 3 已具备完整可观测性的基础上，引入消息队列解耦长耗时 RAG 任务，并最终部署到 Kubernetes 实现自动扩缩容、滚动更新和高可用。

> **Phase 4 按需启动。** 如果 Phase 3 运行后，并发压力在可接受范围内，Phase 4 可以继续推迟。只有当真实出现以下信号时才推进：
> - FastAPI 响应时间因并发而显著增长
> - 需要多实例水平扩容
> - 单机部署存在单点故障风险

### 5.2 验证标准

```bash
# 1. RAG 任务改为异步
curl -k https://localhost/api/ask \
  -H "Authorization: Bearer <token>" \
  -d '{"question":"复杂问题"}'
# → 202 + taskId → RabbitMQ 队列 → FastAPI Worker 消费 → 结果回传 Redis

# 2. Kubernetes 集群中所有 Pod 正常运行
kubectl get pods -n knowflow
kubectl get svc -n knowflow

# 3. 滚动更新时无服务中断
kubectl rollout restart deployment/knowflow-gateway -n knowflow
# → curl 持续访问，零 5xx

# 4. 扩缩容正常
kubectl scale deployment/knowflow-fastapi --replicas=5 -n knowflow
# → 新增 Pod 自动注册健康检查，快速接管流量
```

### 5.3 Phase 4 架构拓扑

```text
                     ┌─────────────────────────────┐
                     │     Kubernetes Cluster       │
                     │                              │
  互联网 ──────────▶ │  ┌─────────┐                 │
                     │  │ Ingress │ (Nginx Ingress) │
                     │  └────┬────┘                 │
                     │       │                      │
                     │  ┌────▼────┐                 │
                     │  │ Gateway │ (Deployment×2)  │
                     │  └────┬────┘                 │
                     │       │                      │
                     │  ┌────┼─────────────┐        │
                     │  │    │             │        │
                     │  ▼    ▼             ▼        │
                     │ ┌──┐ ┌───┐    ┌────────┐    │
                     │ │PG│ │Re │    │RabbitMQ│    │
                     │ └──┘ └───┘    └───┬────┘    │
                     │                   │         │
                     │              ┌────▼────┐    │
                     │              │ FastAPI │    │
                     │              │ (×3)    │    │
                     │              └─────────┘    │
                     └─────────────────────────────┘
```

### 5.4 各组件角色详解

#### 5.4.1 RabbitMQ — 异步任务队列

```text
RabbitMQ 解决的场景：

  Phase 2/3 问题：RAG 请求 → Gateway 等待 → FastAPI 处理（可能 30s+）
  → 如果同时 10 个人问复杂问题，Gateway 线程池可能被耗尽

  Phase 4 方案：
    请求 → Gateway 收到 → 发送消息到 RabbitMQ → 立即返回 202
    FastAPI Worker 从队列消费 → 执行 RAG → 结果存入 Redis
    前端 SSE 轮询 Redis 获取结果

  队列设计：
    队列名：rag.tasks
    交换机：rag.exchange (topic 类型)
    路由键：rag.task.{requestId}

  为什么不是直接 HTTP 调用？
    - 削峰填谷：并发高时消息排队，不会压垮 FastAPI
    - 解耦：FastAPI 挂了，消息不丢，重启后继续消费
    - 可扩展：增加 FastAPI Worker 数量，消费速度线性提升
```

**Gateway 侧消息生产者 (`RagTaskProducer.java`):**

```java
package com.knowflow.gateway.messaging;

import lombok.RequiredArgsConstructor;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.stereotype.Component;

/**
 * RAG 任务生产者：把用户问题发送到 RabbitMQ 队列。
 *
 * 流程：
 *   1. Gateway 收到 POST /api/ask
 *   2. 调用此 producer 发送消息到队列
 *   3. 返回 202 给前端（不再同步等待 FastAPI）
 *   4. FastAPI Worker 从队列消费消息，执行 RAG
 */
@Component
@RequiredArgsConstructor
public class RagTaskProducer {

    private final RabbitTemplate rabbitTemplate;

    /**
     * @param question  用户问题
     * @param requestId 请求 ID（前端用此 ID 轮询结果）
     * @param userId    用户 ID（来自 JWT）
     */
    public void sendTask(String question, String requestId, String userId) {
        // 构造消息体
        String message = String.format(
            "{\"question\":\"%s\",\"requestId\":\"%s\",\"userId\":\"%s\"}",
            question, requestId, userId
        );
        // 发送到交换机 + 路由键（异步，不阻塞）
        rabbitTemplate.convertAndSend(
            "rag.exchange",          // 交换机名
            "rag.task." + requestId, // 路由键
            message                  // 消息体
        );
    }
}
```

#### 5.4.2 Kubernetes — 集群编排

```text
K8s 解决的问题：
  - 自动扩缩容：FastAPI 忙时自动加实例，闲时缩回来
  - 滚动更新：更新镜像时逐个替换 Pod，不中断服务
  - 自愈：Pod 挂了自动重启，节点坏了调度到健康的节点
  - 配置管理：ConfigMap + Secret 统一管理环境差异

关键 K8s 资源：
  Deployment   - 定义 Pod 模板（镜像、副本数、健康检查）
  Service      - 为 Pod 提供稳定网络入口（ClusterIP/LoadBalancer）
  Ingress      - 外部流量入口（替代 Nginx 容器的部分功能）
  ConfigMap    - 非敏感配置（限流参数、日志级别）
  Secret       - 敏感配置（JWT 密钥、API Key）
```

**FastAPI Deployment 示例 (`fastapi-deployment.yaml`):**

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: knowflow-fastapi
  labels:
    app: knowflow-fastapi
spec:
  replicas: 3                         # 运行 3 个副本
  selector:
    matchLabels:
      app: knowflow-fastapi
  template:
    metadata:
      labels:
        app: knowflow-fastapi
        version: v1
    spec:
      containers:
        - name: fastapi
          image: knowflow-fastapi:latest
          ports:
            - containerPort: 8000
          env:
            # 敏感信息从 Secret 引用
            - name: CHATGPT_API_KEY
              valueFrom:
                secretKeyRef:
                  name: knowflow-secrets
                  key: chatgpt-api-key
            - name: JWT_SECRET
              valueFrom:
                secretKeyRef:
                  name: knowflow-secrets
                  key: jwt-secret
          # 存活探针：容器是否还活着
          livenessProbe:
            httpGet:
              path: /api/health
              port: 8000
            initialDelaySeconds: 60    # 留足 ONNX 模型加载时间
            periodSeconds: 10
          # 就绪探针：容器是否准备好接收流量
          readinessProbe:
            httpGet:
              path: /api/health
              port: 8000
            initialDelaySeconds: 30
            periodSeconds: 5
          resources:
            requests:
              memory: "512Mi"
              cpu: "250m"
            limits:
              memory: "2Gi"
              cpu: "1000m"
---
apiVersion: v1
kind: Service
metadata:
  name: knowflow-fastapi
spec:
  selector:
    app: knowflow-fastapi
  ports:
    - port: 8000
      targetPort: 8000
  type: ClusterIP
```

### 5.5 Phase 4 新增文件清单

```text
gateway/src/main/java/knowflow/gateway/
└── messaging/
    └── RagTaskProducer.java          # RabbitMQ 消息生产者

k8s/                                   # Kubernetes 资源描述文件
├── namespace.yaml                     # knowflow 命名空间
├── secrets.yaml                       # JWT 密钥、API Key（加密存储）
├── configmap.yaml                     # 限流参数、日志级别（非敏感）
├── fastapi-deployment.yaml            # FastAPI Deployment + Service
├── gateway-deployment.yaml            # Gateway Deployment + Service
├── nginx-deployment.yaml              # Nginx Deployment + Service
├── ingress.yaml                       # Ingress 规则（替代 docker-compose 的 Nginx 容器）
├── postgres.yaml                      # PostgreSQL StatefulSet + PersistentVolume
├── redis.yaml                         # Redis StatefulSet
└── rabbitmq.yaml                      # RabbitMQ StatefulSet
```

### 5.6 Phase 4 关键概念速查

| 概念 | 一句话解释 |
|------|-----------|
| **消息队列** | 生产者发消息到队列，消费者从队列取消息处理。两者解耦，独立扩缩容 |
| **削峰填谷** | 瞬时高并发时消息积压在队列中，Worker 按自己的节奏取消费，不会被打爆 |
| **Deployment** | K8s 资源，定义 Pod 模板 + 副本数。滚动更新时逐个替换 Pod，不中断服务 |
| **Liveness Probe** | K8s 定期检查容器是否存活，如果不健康就重启 |
| **Readiness Probe** | K8s 检查容器是否准备好接收流量，没准备好就不分配请求给它 |
| **ConfigMap vs Secret** | ConfigMap 存普通配置（明文），Secret 存敏感数据（Base64 编码，配合 RBAC 控制访问） |
| **Ingress** | K8s 外部流量入口。Phase 4 中用 K8s Ingress 替代 docker-compose 中的 Nginx 容器 |

---

## 6. 项目目录总览（Phase 4 完结后）

```text
KnowFlow/
│
├── src/                               # Python RAG 源码（不动）
├── configs/                           # Python 配置（不动）
├── knowledge_base/                    # 知识库资产（不动）
├── frontend/                          # Vue 前端
│
├── gateway/                           # 【Java Gateway 项目】
│   ├── pom.xml
│   ├── Dockerfile.gateway
│   └── src/main/
│       ├── java/knowflow/gateway/
│       │   ├── GatewayApplication.java
│       │   ├── auth/                  # 认证模块 (Phase 2)
│       │   │   ├── AuthController.java
│       │   │   ├── AuthService.java
│       │   │   ├── JwtUtil.java
│       │   │   ├── UserEntity.java
│       │   │   ├── UserRepository.java
│       │   │   └── dto/...
│       │   ├── filter/                # 过滤器 (Phase 2)
│       │   │   ├── JwtAuthFilter.java
│       │   │   └── RateLimitKeyResolver.java
│       │   ├── config/                # 配置类 (Phase 2)
│       │   │   ├── RedisConfig.java
│       │   │   └── SecurityConfig.java
│       │   └── messaging/             # RabbitMQ (Phase 4)
│       │       └── RagTaskProducer.java
│       └── resources/
│           └── application.yml
│
├── config/                             # 监控栈配置 (Phase 3)
│   ├── prometheus.yml
│   ├── grafana-dashboards/
│   │   ├── jvm-overview.json
│   │   └── gateway-api.json
│   └── loki-config.yml
│
├── k8s/                               # Kubernetes 资源 (Phase 4)
│   ├── namespace.yaml
│   ├── secrets.yaml
│   ├── configmap.yaml
│   ├── fastapi-deployment.yaml
│   ├── gateway-deployment.yaml
│   ├── nginx-deployment.yaml
│   ├── ingress.yaml
│   ├── postgres.yaml
│   ├── redis.yaml
│   └── rabbitmq.yaml
│
├── docker-compose.yml                 # 开发编排
├── docker-compose.monitoring.yml      # 监控栈独立 compose (Phase 3)
├── Dockerfile.python                  # Python 服务镜像
├── nginx.conf                         # Nginx 配置
└── certs/                             # SSL 证书
```

---

## 7. 技术栈演进总览

| 中间件 | Phase 1 | Phase 2 | Phase 3 | Phase 4 |
|--------|---------|---------|---------|---------|
| **数据库** | 无 | PostgreSQL | PostgreSQL | PostgreSQL (+ StatefulSet) |
| **用户存储** | 无 | PostgreSQL + BCrypt | PostgreSQL + BCrypt | PostgreSQL + BCrypt |
| **Redis** | 无 | 单机 `redis:7-alpine` | 单机 + 资源限制 | Redis Cluster (K8s StatefulSet) |
| **监控** | Docker logs | Docker logs | Prometheus + Grafana | 同上 (K8s 原生 ServiceMonitor) |
| **日志** | 本地 stdout | 本地 stdout JSON | Loki + Promtail | 同上 (K8s DaemonSet) |
| **消息队列** | 无 | 无 | 无 | RabbitMQ Cluster |
| **编排** | Docker Compose | Docker Compose | Docker Compose (生产加固) | Kubernetes |
| **SSL 证书** | OpenSSL 自签 | OpenSSL 自签 | Let's Encrypt | cert-manager (K8s) |

---

## 8. 风险与注意事项

### 8.1 SSE 透传

**风险：** Nginx 或 Gateway 缓冲导致事件流延迟、卡死。
**对策：**
- Nginx: `proxy_buffering off; proxy_read_timeout 300s;`
- Gateway: 对 SSE 路由使用 `DedupeResponseHeader` 过滤器跳过缓冲

### 8.2 JWT 密钥泄露

**风险：** 密钥泄露 → 攻击者可伪造任意用户 Token。
**对策：**
- 密钥仅通过 K8s Secret / 环境变量注入，绝不写入代码或 yml 文件
- 定期轮换密钥

### 8.3 Redis 单点

**风险：** Redis 宕机 → 限流失效 + 黑名单失效 + 刷新令牌失效。
**对策：**
- Phase 2/3 可接受（Gateway 降级为不校验限流/黑名单，用户需重新登录）
- Phase 4 部署 Redis Cluster 或使用云服务 Redis

### 8.4 Python 服务健康检查

**风险：** FastAPI 启动慢（加载 ONNX 模型） → 过早分配流量 → 请求失败。
**对策：**
- Docker Compose: `healthcheck.start_period = 60s`
- K8s: `livenessProbe.initialDelaySeconds ≥ 60s`
- Python 侧提供 `/api/health` 端点（模型加载完成后才返回 200）

### 8.5 监控与业务耦合

**风险：** 监控栈（Prometheus/Grafana/Loki）和业务服务混在同一 docker-compose.yml → 监控挂掉可能影响业务感知。
**对策：**
- Phase 3 将监控栈拆分到独立 `docker-compose.monitoring.yml`
- 业务 `docker-compose.yml` 只依赖 PostgreSQL + Redis

---

## 9. 下一步

1. 用户 Review 本文档
2. 确认 Phase 1 优先启动
3. 进入 `writing-plans` 技能生成详细实施计划
