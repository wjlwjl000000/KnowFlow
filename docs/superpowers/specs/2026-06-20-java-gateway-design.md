# KnowFlow Java Gateway 生产级部署方案

Status: Draft
Last Updated: 2026-06-20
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
| **Redis** | Token 黑名单、限流计数、刷新令牌 | Phase 2 |
| **H2 Database** | 嵌入式用户数据库（可升迁 MySQL/PG） | Phase 2 |
| **Nacos** | 服务注册发现、动态配置中心 | Phase 3 |
| **RabbitMQ** | 异步任务队列（长耗时 RAG 任务解耦） | Phase 3 |
| **Docker Compose** | 本地开发 / 单机部署编排 | Phase 1 |
| **Kubernetes** | 生产集群编排 | Phase 3 |

### 0.3 开发节奏

```text
Phase 1 (最简通路)  →  Phase 2 (安全加固)  →  Phase 3 (服务治理)
   Nginx+Gateway+FastAPI   +JWT+Redis+RateLimit   +Nacos+RabbitMQ+K8s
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
        │   Auth    │ │  Redis  │   │    Nacos    │
        │  Service  │ │  :6379  │   │   :8848     │
        │  (内置)    │ │         │   │  (Phase 3)  │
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
| Auth Service | 注册/登录/刷新/登出、签发 JWT、密码加密存储 |
| Redis | 缓存限流计数器、Token 黑名单、刷新令牌白名单 |
| Nacos | 服务注册发现（Gateway 自动发现 FastAPI 实例）、动态配置热更新 |
| RabbitMQ | 解耦长耗时 RAG 任务（异步消费、削峰填谷） |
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

        <!-- JPA + H2：用户数据持久化（嵌入式数据库，零安装，可升迁 MySQL/PG） -->
        <dependency>
            <groupId>org.springframework.boot</groupId>
            <artifactId>spring-boot-starter-data-jpa</artifactId>
        </dependency>
        <dependency>
            <groupId>com.h2database</groupId>
            <artifactId>h2</artifactId>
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
  # H2 数据库（用户表存储）
  # =====================================================================
  datasource:
    # 文件持久化模式：docker restart 后数据不丢失
    url: jdbc:h2:file:/data/auth-db;DB_CLOSE_ON_EXIT=FALSE
    driver-class-name: org.h2.Driver
    username: sa
    password:
  jpa:
    hibernate:
      ddl-auto: update            # 自动创建/更新表（开发模式，生产改为 validate）
    show-sql: false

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
      - redis                       # 【新增依赖】
    environment:
      - JWT_SECRET=${JWT_SECRET}    # 【新增】密钥从环境变量注入
      - REDIS_HOST=redis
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

---

## 4. Phase 3 — 服务治理 + 消息队列 + Kubernetes

### 4.1 目标

在 Phase 2 安全完好的基础上，引入服务注册发现（Nacos）、动态配置（Nacos Config）、异步任务解耦（RabbitMQ），并最终部署到 Kubernetes 集群。

### 4.2 验证标准

```bash
# 1. Nacos 控制台可见 Gateway 和 FastAPI 均已注册
open http://localhost:8848/nacos

# 2. 动态调整限流参数无需重启 Gateway
#    在 Nacos 配置中心修改 rate-limit 参数 → Gateway 热更新

# 3. 长耗时 RAG 任务改为异步
curl -k https://localhost/api/ask \
  -H "Authorization: Bearer <token>" \
  -d '{"question":"复杂问题"}'
# → 202 + taskId → RabbitMQ 队列 → FastAPI Worker 消费 → 结果回传

# 4. Kubernetes 集群中所有 Pod 正常运行
kubectl get pods
kubectl get svc

# 5. 滚动更新时无服务中断
kubectl rollout restart deployment/knowflow-gateway
# → curl 持续访问，零 5xx
```

### 4.3 Phase 3 架构拓扑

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
                     │ │Na│ │Re │    │RabbitMQ│    │
                     │ │cos│ │dis│    └───┬────┘    │
                     │ └──┘ └───┘        │         │
                     │               ┌───▼────┐    │
                     │               │FastAPI │    │
                     │               │ (×3)   │    │
                     │               └────────┘    │
                     └─────────────────────────────┘
```

### 4.4 各组件角色详解

#### 4.4.1 Nacos — 服务注册 + 动态配置

```text
Nacos 解决两个问题：

1. 服务发现
   - FastAPI 启动时向 Nacos 注册：fastapi:8000
   - Gateway 从 Nacos 订阅服务列表 → 自动发现 FastAPI 实例
   - FastAPI 缩容/扩容/new IP → Gateway 自动感知，不需要改配置重启

   等价于：
     Phase 1-2: uri: http://fastapi:8000 (写死)
     Phase 3:   uri: lb://knowflow-fastapi   (Nacos 动态发现)

2. 动态配置
   - 限流参数、JWT 有效期、日志级别 → 存 Nacos 配置中心
   - 修改配置 → Nacos 推送变更通知 → Gateway 热更新（无需重启）
   - 效果：凌晨调高限流阈值应对活动，2 秒生效
```

**注意：Python 服务注册 Nacos 的方案。** FastAPI 是 Python 进程，无法直接使用 Nacos Java SDK。两种方案：
- **方案 A（推荐）：Nacos Sidecar** — 在 FastAPI Pod 中加一个轻量 Sidecar 容器，通过 HTTP API 代为注册
- **方案 B：Python 脚本** — FastAPI 启动后调用 Nacos HTTP API 自行注册（`curl -X POST http://nacos:8848/nacos/v1/ns/instance`）

Phase 3 实施时根据运维环境选择。Gateway 侧对两种方案无感知（都通过 Nacos Discovery 订阅）。

**Key Changes in `application.yml` (Phase 3):**

```yaml
spring:
  cloud:
    nacos:
      discovery:
        server-addr: nacos:8848       # Nacos 服务地址
        namespace: ${NACOS_NAMESPACE:dev}
        group: knowflow
    gateway:
      routes:
        - id: knowflow-api
          uri: lb://knowflow-fastapi   # lb:// = 负载均衡 + 服务发现
          predicates:
            - Path=/api/ask/**
    config:
      import:
        - optional:nacos:knowflow-gateway.yaml  # 动态配置源
```

#### 4.4.2 RabbitMQ — 异步任务队列

```text
RabbitMQ 解决的场景：

  Phase 2 问题：RAG 请求 → Gateway 等待 → FastAPI 处理（可能 30s+）
  → 如果同时 10 个人问复杂问题，Gateway 线程池可能被耗尽

  Phase 3 方案：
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

#### 4.4.3 Kubernetes — 集群编排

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
            initialDelaySeconds: 30    # 启动 30 秒后才开始检查
            periodSeconds: 10          # 每 10 秒检查一次
          # 就绪探针：容器是否准备好接收流量
          readinessProbe:
            httpGet:
              path: /api/health
              port: 8000
            initialDelaySeconds: 10
            periodSeconds: 5
          resources:
            requests:
              memory: "512Mi"          # 调度保证的最低资源
              cpu: "250m"
            limits:
              memory: "2Gi"            # 硬上限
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
  type: ClusterIP                      # 集群内部访问
```

### 4.5 Phase 3 新增文件清单

```text
gateway/src/main/java/knowflow/gateway/
├── messaging/
│   └── RagTaskProducer.java          # RabbitMQ 消息生产者
└── nacos/
    └── NacosConfigListener.java      # 动态配置监听器

k8s/                                   # Kubernetes 资源描述文件
├── namespace.yaml                     # knowflow 命名空间
├── secrets.yaml                       # JWT 密钥、API Key（加密存储）
├── configmap.yaml                     # 限流参数、日志级别（非敏感）
├── fastapi-deployment.yaml            # FastAPI Deployment + Service
├── gateway-deployment.yaml            # Gateway Deployment + Service
├── nginx-deployment.yaml              # Nginx Deployment + Service
├── ingres.yaml                        # Ingress 规则
├── redis.yaml                         # Redis StatefulSet
├── rabbitmq.yaml                      # RabbitMQ StatefulSet
└── nacos.yaml                         # Nacos StatefulSet
```

### 4.6 Phase 3 关键概念速查

| 概念 | 一句话解释 |
|------|-----------|
| **服务发现** | 服务启动时自动注册到 Nacos，调用方从 Nacos 获取可用实例列表，无需硬编码 IP:Port |
| **动态配置** | 运行时修改 Nacos 中的配置值，订阅者（Gateway）在几秒内自动刷新，无需重启 |
| **消息队列** | 生产者发消息到队列，消费者从队列取消息处理。两者解耦，独立扩缩容 |
| **削峰填谷** | 瞬时高并发时消息积压在队列中，Worker 按自己的节奏取消费，不会被打爆 |
| **Deployment** | K8s 资源，定义 Pod 模板 + 副本数。滚动更新时逐个替换 Pod，不中断服务 |
| **Liveness Probe** | K8s 定期检查容器是否存活，如果不健康就重启 |
| **Readiness Probe** | K8s 检查容器是否准备好接收流量，没准备好就不分配请求给它 |
| **ConfigMap vs Secret** | ConfigMap 存普通配置（明文），Secret 存敏感数据（Base64 编码，配合 RBAC 权限控制访问） |

---

## 5. 项目目录总览（Phase 3 完结后）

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
│       │   ├── auth/                  # 认证模块
│       │   │   ├── AuthController.java
│       │   │   ├── AuthService.java
│       │   │   ├── JwtUtil.java
│       │   │   ├── UserEntity.java
│       │   │   ├── UserRepository.java
│       │   │   └── dto/...
│       │   ├── filter/               # 过滤器
│       │   │   ├── JwtAuthFilter.java
│       │   │   └── RateLimitKeyResolver.java
│       │   ├── config/               # 配置类
│       │   │   ├── RedisConfig.java
│       │   │   └── SecurityConfig.java
│       │   ├── messaging/            # RabbitMQ（Phase 3）
│       │   │   └── RagTaskProducer.java
│       │   └── nacos/                # Nacos（Phase 3）
│       │       └── NacosConfigListener.java
│       └── resources/
│           └── application.yml
│
├── k8s/                              # 【Kubernetes 资源】（Phase 3）
│   ├── namespace.yaml
│   ├── secrets.yaml
│   ├── configmap.yaml
│   ├── fastapi-deployment.yaml
│   ├── gateway-deployment.yaml
│   ├── nginx-deployment.yaml
│   ├── ingress.yaml
│   ├── redis.yaml
│   ├── rabbitmq.yaml
│   └── nacos.yaml
│
├── docker-compose.yml                # 本地开发编排
├── docker-compose.prod.yml           # 生产单机编排
├── Dockerfile.python                 # Python 服务镜像
├── nginx.conf                        # Nginx 配置
└── certs/                            # SSL 证书
```

---

## 6. 中间件升迁路径

| 中间件 | Phase 2 (开发/单机) | Phase 3 (生产/集群) | 升迁方式 |
|--------|-------------------|--------------------|---------|
| **数据库** | H2 嵌入式 | PostgreSQL / MySQL | 改 `spring.datasource.url` + 驱动依赖 |
| **Redis** | 单机 `redis:7-alpine` | Redis Cluster / Sentinel | K8s StatefulSet 或云服务 |
| **RabbitMQ** | 无 | RabbitMQ Cluster | K8s StatefulSet 或云服务 |
| **Nacos** | 无 | Nacos Cluster | K8s StatefulSet |
| **SSL 证书** | OpenSSL 自签 | Let's Encrypt / 采购证书 | cert-manager (K8s) 或挂载 Secret |
| **日志** | 本地文件 | ELK / Loki | `docker logging driver` 或 Sidecar 采集 |
| **监控** | Actuator `/actuator/health` | Prometheus + Grafana | Micrometer 指标暴露 |

---

## 7. 风险与注意事项

### 7.1 SSE 透传

**风险：** Nginx 或 Gateway 缓冲导致事件流延迟、卡死。
**对策：**
- Nginx: `proxy_buffering off; proxy_read_timeout 300s;`
- Gateway: 对 SSE 路由使用 `DedupeResponseHeader` 过滤器跳过缓冲

### 7.2 JWT 密钥泄露

**风险：** 密钥泄露 → 攻击者可伪造任意用户 Token。
**对策：**
- 密钥仅通过 K8s Secret / 环境变量注入，绝不写入代码或 yml 文件
- 定期轮换（Phase 3 后可利用 Nacos 动态配置 + JWT kid 机制）

### 7.3 Redis 单点

**风险：** Redis 宕机 → 限流失效 + 黑名单失效 + 刷新令牌失效。
**对策：**
- Phase 2 可接受（Gateway 降级为不校验限流/黑名单）
- Phase 3 部署 Redis Cluster 或使用云服务 Redis

### 7.4 Python 服务健康检查

**风险：** FastAPI 启动慢（加载 ONNX 模型） → K8s 过早分配流量 → 请求失败。
**对策：**
- `livenessProbe.initialDelaySeconds` 设足够长（≥ 60s）
- Python 侧提供轻量 `/api/health` 端点（模型加载完成后才返回 200）

---

## 8. 下一步

1. 用户 Review 本文档
2. 确认 Phase 1 优先启动
3. 进入 `writing-plans` 技能生成详细实施计划
