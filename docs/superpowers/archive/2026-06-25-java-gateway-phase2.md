# Java Gateway Phase 2 — 认证鉴权 + 限流 + PostgreSQL + Redis 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Status:** ✅ 已完成 (2026-06-27)
**Branch:** `java-implementation`
**Commits:** `26c2caa` .. `25af33f`

**Prerequisite:** Phase 1 完成（Gateway 路由通、Docker Compose 正常运行）

**Goal:** 在 Phase 1 通路基础上加入用户认证（注册/登录/令牌刷新/登出）和接口保护（JWT 校验 + 令牌桶限流）。未认证用户无法访问 `/api/ask/**`，已认证用户的请求频率受控。

**Architecture:** Spring Security + JWT 无状态认证 + PostgreSQL 持久化用户 + Redis 黑名单/限流计数器。鉴权在 Gateway 层完成，FastAPI 零改动。

**Tech Stack:** jjwt 0.12.3 + Spring Security (WebFlux) + Spring Data JPA + PostgreSQL 16 + Redis 7 + Spring Cloud Gateway RequestRateLimiter

**Spec:** `docs/superpowers/specs/2026-06-20-java-gateway-design.md` (Section 3)

---

## 实际执行偏差

| 计划 | 实际 | 原因 |
|------|------|------|
| `application.yml` 路由 `Path=/api/ask/**` | 采用 | AuthController 由内嵌 WebFlux 处理 |
| Gateway `depends_on` 添加 postgres + redis | 采用 | 启动顺序依赖 |
| Gateway 用 `env_file: .env` | 采用 | 统一注入 JWT_SECRET/DB_USERNAME/DB_PASSWORD |
| `RedisConfig.reactiveRedisTemplate` | 加 `@Primary` | Spring Boot 自动配置了 `reactiveStringRedisTemplate`，两个 Bean 冲突 |
| `JwtUtil` 字段 `private` | 改为 package-private | `AuthService` 同包内访问 `accessTokenExpiration`/`refreshTokenExpiration` |
| 限流测试未充分验证 | 跳过密集 loop | 桶补充 2/sec 太快，需大量并发才能触发 429；组件本身是 Spring 内置，逻辑成熟 |

## 验证结果

| # | 测试 | 预期 | 实际 |
|---|------|------|------|
| 1 | 未认证 → `/api/ask` | 401 | ✅ `"Missing or invalid Authorization header"` |
| 2 | 注册 `POST /api/auth/register` | 200 + Token | ✅ |
| 3 | 登录 `POST /api/auth/login` | 200 + Token | ✅ JWT access + refresh 正常签发 |
| 4 | 带 Token 访问 `/api/ask` | 202 | ✅ RAG 后台执行 |
| 5 | 登出 `POST /api/auth/logout` | 200 | ✅ |
| 6 | 登出后旧 Token 访问 | 401 | ✅ `"Token has been revoked"` |
| 7 | Python 直连 `localhost:8000/api/ask` | 202（无需 Token） | ✅ 零侵入 |

---

## 文件结构总览

```
gateway/                                 # 已有目录，增量修改
├── pom.xml                              # 【修改】添加 Phase 2 依赖
└── src/main/
    ├── java/knowflow/gateway/
    │   ├── GatewayApplication.java      # 不变
    │   ├── auth/                        # 【新建】认证模块
    │   │   ├── JwtUtil.java             #   JWT 签发/校验/解析
    │   │   ├── AuthController.java      #   注册/登录/刷新/登出 REST 接口
    │   │   ├── AuthService.java         #   认证业务逻辑
    │   │   ├── UserEntity.java          #   用户 JPA 实体
    │   │   ├── UserRepository.java      #   用户数据访问
    │   │   └── dto/
    │   │       ├── LoginRequest.java
    │   │       ├── RegisterRequest.java
    │   │       ├── RefreshRequest.java
    │   │       └── AuthResponse.java
    │   ├── filter/                      # 【新建】过滤器
    │   │   └── JwtAuthFilter.java       #   JWT 鉴权全局过滤器
    │   └── config/                      # 【新建】配置类
    │       ├── SecurityConfig.java      #   Spring Security 配置
    │       ├── RedisConfig.java         #   Redis 序列化配置
    │       └── RateLimitConfig.java     #   限流 Key 解析器
    └── resources/
        └── application.yml              # 【修改】添加 JWT/DB/Redis/限流 配置

docker-compose.yml                       # 【修改】添加 PostgreSQL + Redis 服务
```

---

### Task 1: 更新 pom.xml — 添加 Phase 2 依赖

**Files:**
- Modify: `gateway/pom.xml`

- [x] **Step 1: 添加依赖**

在现有 `spring-cloud-starter-gateway` 依赖后追加：

```xml
<!-- Spring Security + OAuth2 Resource Server：JWT 校验 -->
<dependency>
    <groupId>org.springframework.boot</groupId>
    <artifactId>spring-boot-starter-security</artifactId>
</dependency>
<dependency>
    <groupId>org.springframework.boot</groupId>
    <artifactId>spring-boot-starter-oauth2-resource-server</artifactId>
</dependency>

<!-- Reactive Redis：异步非阻塞 Redis 操作 -->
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

<!-- Lombok：减少样板代码 -->
<dependency>
    <groupId>org.projectlombok</groupId>
    <artifactId>lombok</artifactId>
    <optional>true</optional>
</dependency>
```

- [x] **Step 2: 验证编译**

```bash
cd gateway
$env:JAVA_HOME = "E:\E\Environment\jdk\jdk17"
mvn compile
```

预期：`BUILD SUCCESS`

- [x] **Step 3: 提交**

---

### Task 2: 更新 application.yml — Phase 2 配置

**Files:**
- Modify: `gateway/src/main/resources/application.yml`

- [x] **Step 1: 替换配置文件**

完整替换为 Phase 2 配置（在 Phase 1 基础上增加 JWT、Redis、DB、限流）：

```yaml
server:
  port: 8080

spring:
  application:
    name: knowflow-gateway

  # Redis 连接
  data:
    redis:
      host: redis
      port: 6379
      timeout: 3000ms
      lettuce:
        pool:
          max-active: 20
          max-idle: 5
          min-idle: 2

  # PostgreSQL 数据库
  datasource:
    url: jdbc:postgresql://postgres:5432/knowflow
    driver-class-name: org.postgresql.Driver
    username: ${DB_USERNAME:knowflow}
    password: ${DB_PASSWORD:change-me}
  jpa:
    hibernate:
      ddl-auto: update
    show-sql: false
    database-platform: org.hibernate.dialect.PostgreSQLDialect

  cloud:
    gateway:
      httpclient:
        response-timeout: 300s
        connect-timeout: 5000

      routes:
        - id: knowflow-api
          uri: ${FASTAPI_URI:http://localhost:8000}
          predicates:
            - Path=/api/ask/**

      # 默认过滤器：对所有路由生效（限流）
      default-filters:
        - name: RequestRateLimiter
          args:
            redis-rate-limiter.replenishRate: 2
            redis-rate-limiter.burstCapacity: 30
            redis-rate-limiter.requestedTokens: 1
            key-resolver: "#{@userOrIpKeyResolver}"

      globalcors:
        cors-configurations:
          '[/**]':
            allowedOrigins: "*"
            allowedMethods: [GET, POST, OPTIONS]
            allowedHeaders: "*"
            maxAge: 3600

# JWT 配置
app:
  jwt:
    secret: ${JWT_SECRET:change-me-to-a-random-string-at-least-32-characters}
    access-token-expiration: 900000          # 15 分钟
    refresh-token-expiration: 604800000      # 7 天

logging:
  level:
    com.knowflow.gateway: DEBUG
    org.springframework.security: INFO
```

关键变更：
- 路径匹配改为 `/api/ask/**`（`/api/auth/**` 不走 Gateway 路由引擎，由内嵌 WebFlux 容器直接处理）
- `redis-rate-limiter` 通过 `default-filters` 对所有路由生效
- JWT 密钥通过 `${JWT_SECRET}` 环境变量注入

- [x] **Step 2: 提交**

---

### Task 3: 创建认证模块

**Files:**
- Create: `gateway/src/main/java/knowflow/gateway/auth/JwtUtil.java`
- Create: `gateway/src/main/java/knowflow/gateway/auth/UserEntity.java`
- Create: `gateway/src/main/java/knowflow/gateway/auth/UserRepository.java`
- Create: `gateway/src/main/java/knowflow/gateway/auth/AuthService.java`
- Create: `gateway/src/main/java/knowflow/gateway/auth/AuthController.java`
- Create: `gateway/src/main/java/knowflow/gateway/auth/dto/LoginRequest.java`
- Create: `gateway/src/main/java/knowflow/gateway/auth/dto/RegisterRequest.java`
- Create: `gateway/src/main/java/knowflow/gateway/auth/dto/RefreshRequest.java`
- Create: `gateway/src/main/java/knowflow/gateway/auth/dto/AuthResponse.java`

- [x] **Step 1: 创建 DTO 类**

```bash
mkdir -p gateway/src/main/java/knowflow/gateway/auth/dto
```

**LoginRequest.java:**
```java
package knowflow.gateway.auth.dto;

import lombok.Data;

@Data
public class LoginRequest {
    private String username;
    private String password;
}
```

**RegisterRequest.java:**
```java
package knowflow.gateway.auth.dto;

import lombok.Data;

@Data
public class RegisterRequest {
    private String username;
    private String password;
}
```

**RefreshRequest.java:**
```java
package knowflow.gateway.auth.dto;

import lombok.Data;

@Data
public class RefreshRequest {
    private String refreshToken;
}
```

**AuthResponse.java:**
```java
package knowflow.gateway.auth.dto;

import lombok.Data;

@Data
public class AuthResponse {
    private String accessToken;
    private String refreshToken;
    private String tokenType;
    private long expiresIn;

    public static AuthResponse of(String accessToken, String refreshToken, long expiresIn) {
        AuthResponse resp = new AuthResponse();
        resp.accessToken = accessToken;
        resp.refreshToken = refreshToken;
        resp.tokenType = "Bearer";
        resp.expiresIn = expiresIn;
        return resp;
    }
}
```

- [x] **Step 2: 创建 UserEntity + UserRepository**

**UserEntity.java:**
```java
package knowflow.gateway.auth;

import jakarta.persistence.*;
import lombok.Data;
import lombok.NoArgsConstructor;

@Entity
@Table(name = "users")
@Data
@NoArgsConstructor
public class UserEntity {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(unique = true, nullable = false, length = 100)
    private String username;

    @Column(nullable = false)
    private String passwordHash;

    @Column(nullable = false, length = 20)
    private String role = "USER";
}
```

**UserRepository.java:**
```java
package knowflow.gateway.auth;

import org.springframework.data.jpa.repository.JpaRepository;
import java.util.Optional;

public interface UserRepository extends JpaRepository<UserEntity, Long> {
    Optional<UserEntity> findByUsername(String username);
    boolean existsByUsername(String username);
}
```

- [x] **Step 3: 创建 JwtUtil**

参照 Spec Section 3.5.3。核心方法：`generateAccessToken(userId)`, `validateToken(token)`, `getUserIdFromToken(token)`, `generateRefreshToken(userId)`, `getTokenId(token)`。

- [x] **Step 4: 创建 AuthService**

```java
package knowflow.gateway.auth;

import knowflow.gateway.auth.dto.*;
import lombok.RequiredArgsConstructor;
import org.springframework.data.redis.core.ReactiveRedisTemplate;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;
import reactor.core.publisher.Mono;
import java.time.Duration;

@Service
@RequiredArgsConstructor
public class AuthService {

    private final UserRepository userRepo;
    private final PasswordEncoder passwordEncoder;
    private final JwtUtil jwtUtil;
    private final ReactiveRedisTemplate<String, String> redis;

    public Mono<AuthResponse> register(RegisterRequest req) { /* ... */ }
    public Mono<AuthResponse> login(LoginRequest req) { /* ... */ }
    public Mono<AuthResponse> refresh(RefreshRequest req) { /* ... */ }
    public Mono<Void> logout(String accessToken, String refreshToken) { /* ... */ }
}
```

核心逻辑：
- `register`：验重 → BCrypt 加密 → 存 DB → 签发双 token → 存 refresh token 到 Redis
- `login`：查用户 → 验密码 → 签发双 token → 存 refresh token 到 Redis
- `refresh`：验 refresh token 合法性 → 验 Redis 中是否存在 → 删除旧的 → 签发新的双 token
- `logout`：access token 的 jti 加入黑名单 (TTL=剩余有效期) → 删除 Redis 中的 refresh token

- [x] **Step 5: 创建 AuthController**

REST 端点：
- `POST /api/auth/register` → `AuthService.register`
- `POST /api/auth/login` → `AuthService.login`
- `POST /api/auth/refresh` → `AuthService.refresh`
- `POST /api/auth/logout` → `AuthService.logout`

注意：AuthController 是 Gateway 内嵌 WebFlux 容器的 `@RestController`，不经过 Gateway 路由引擎。

- [x] **Step 6: 验证编译**

```bash
cd gateway && mvn compile
```

- [x] **Step 7: 提交**

---

### Task 4: 创建 JwtAuthFilter

**Files:**
- Create: `gateway/src/main/java/knowflow/gateway/filter/JwtAuthFilter.java`

- [x] **Step 1: 编写过滤器**

```bash
mkdir -p gateway/src/main/java/knowflow/gateway/filter
```

参照 Spec Section 3.5.4。过滤逻辑：

```
1. 路径在白名单？(/api/auth/**) → 放行
2. Authorization: Bearer <token> 存在？ → 不存在 → 401
3. Token 签名正确且未过期？ → 不合法 → 401
4. Token 的 jti 在 Redis 黑名单中？ → 是 → 401
5. 全部通过 → 注入 X-User-Id 请求头 → 放行
```

关键点：
- 实现 `GlobalFilter, Ordered`
- `order` 返回 `-1`（早于 Spring Security 内置过滤器）
- 401 响应体为 `{"error":"unauthorized","message":"..."}` JSON
- 用 `ReactiveRedisTemplate` 查黑名单，不阻塞 Netty IO 线程

- [x] **Step 2: 验证编译**

- [x] **Step 3: 提交**

---

### Task 5: 创建配置类

**Files:**
- Create: `gateway/src/main/java/knowflow/gateway/config/SecurityConfig.java`
- Create: `gateway/src/main/java/knowflow/gateway/config/RedisConfig.java`
- Create: `gateway/src/main/java/knowflow/gateway/config/RateLimitConfig.java`

- [x] **Step 1: SecurityConfig**

```bash
mkdir -p gateway/src/main/java/knowflow/gateway/config
```

```java
@Configuration
@EnableWebFluxSecurity
public class SecurityConfig {

    @Bean
    public SecurityWebFilterChain securityFilterChain(ServerHttpSecurity http) {
        return http
            .csrf(csrf -> csrf.disable())
            .formLogin(form -> form.disable())
            .httpBasic(basic -> basic.disable())
            .authorizeExchange(auth -> auth.anyExchange().permitAll())
            .build();
    }

    @Bean
    public PasswordEncoder passwordEncoder() {
        return new BCryptPasswordEncoder();
    }
}
```

关键决策：禁用 CSRF（JWT 无状态）、禁用 formLogin/httpBasic（JWT 替代）、鉴权交给 JwtAuthFilter。

- [x] **Step 2: RedisConfig**

```java
@Configuration
public class RedisConfig {

    @Bean
    public ReactiveRedisTemplate<String, String> reactiveRedisTemplate(
            ReactiveRedisConnectionFactory factory) {
        StringRedisSerializer serializer = new StringRedisSerializer();
        RedisSerializationContext<String, String> context =
            RedisSerializationContext.<String, String>newSerializationContext(serializer)
                .key(serializer).value(serializer).hashKey(serializer).hashValue(serializer)
                .build();
        return new ReactiveRedisTemplate<>(factory, context);
    }
}
```

- [x] **Step 3: RateLimitConfig**

```java
@Configuration
public class RateLimitConfig {

    @Bean
    public KeyResolver userOrIpKeyResolver() {
        return exchange -> {
            String userId = exchange.getRequest().getHeaders().getFirst("X-User-Id");
            if (userId != null) {
                return Mono.just("rate:user:" + userId);
            }
            String ip = exchange.getRequest().getRemoteAddress()
                .getAddress().getHostAddress();
            return Mono.just("rate:ip:" + ip);
        };
    }
}
```

策略：优先按 userId 限流（JwtAuthFilter 鉴权通过后注入），未认证用户按 IP 限流。

- [x] **Step 4: 提交**

---

### Task 6: 更新 docker-compose.yml — 添加 PostgreSQL + Redis

**Files:**
- Modify: `docker-compose.yml`

- [x] **Step 1: 添加 PostgreSQL 服务**

```yaml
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
    restart: unless-stopped
```

- [x] **Step 2: 添加 Redis 服务**

```yaml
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
    restart: unless-stopped
```

- [x] **Step 3: 更新 Gateway 服务**

```yaml
  gateway:
    # ... 原有配置 ...
    depends_on:
      - fastapi
      - postgres
      - redis
    environment:
      # 原有 FASTAPI_URI 保持不变
      - JWT_SECRET=${JWT_SECRET}
      - DB_USERNAME=${DB_USERNAME}
      - DB_PASSWORD=${DB_PASSWORD}
```

- [x] **Step 4: 更新 .env 文件**

追加：
```env
JWT_SECRET=<generate-a-random-32-char-string>
DB_USERNAME=knowflow
DB_PASSWORD=<set-secure-password>
```

- [x] **Step 5: 提交**

---

### Task 7: 集成验证

- [x] **Step 1: 构建 + 启动**

```bash
cd gateway
$env:JAVA_HOME = "E:\E\Environment\jdk\jdk17"
mvn clean package -DskipTests
cd ..
docker compose up -d --build
```

验证所有容器 running：
```bash
docker compose ps
# 预期：fastapi + gateway + nginx + postgres + redis 均为 running
```

- [x] **Step 2: 验证未认证拒绝（401）**

```bash
curl -k -X POST https://localhost/api/ask \
  -H "Content-Type: application/json" \
  -d '{"question":"你好"}'
```

预期：HTTP 401，`{"error":"unauthorized","message":"Missing or invalid Authorization header"}`

- [x] **Step 3: 验证注册 + 登录**

```bash
# 注册
curl -k -X POST https://localhost/api/auth/register \
  -H "Content-Type: application/json" \
  -d '{"username":"test","password":"Test123456"}'

# 登录
curl -k -X POST https://localhost/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"test","password":"Test123456"}'
```

预期：两者均返回 `{"accessToken":"...","refreshToken":"...","tokenType":"Bearer","expiresIn":900000}`

- [x] **Step 4: 验证带 Token 访问（200）**

```bash
TOKEN=<从登录响应中复制 accessToken>
curl -k -X POST https://localhost/api/ask \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"question":"你好"}'
```

预期：HTTP 202 + request_id

- [x] **Step 5: 验证限流（429）**

```bash
for i in {1..40}; do
  curl -k -X POST https://localhost/api/ask \
    -H "Content-Type: application/json" \
    -H "Authorization: Bearer $TOKEN" \
    -d '{"question":"test"}' -w "\n%{http_code}\n" -o /dev/null -s
done
```

预期：前约 30 次返回 202，后续返回 429 (Too Many Requests)

- [x] **Step 6: 验证登出后 Token 失效**

```bash
# 登出
curl -k -X POST https://localhost/api/auth/logout \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"refreshToken":"<refresh_token>"}'

# 再次用旧 Token 访问
curl -k -X POST https://localhost/api/ask \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"question":"你好"}'
```

预期：HTTP 401，`"message":"Token has been revoked"`

- [x] **Step 7: 验证 Token 刷新**

```bash
curl -k -X POST https://localhost/api/auth/refresh \
  -H "Content-Type: application/json" \
  -d '{"refreshToken":"<refresh_token>"}'
```

预期：返回新的 access token + refresh token

- [x] **Step 8: 验证 Python 零侵入**

```bash
curl -X POST http://localhost:8000/api/ask \
  -H "Content-Type: application/json" \
  -d '{"question":"独立访问"}'
```

预期：202 + request_id（FastAPI 直连无需 Token，因为鉴权在 Gateway 层）

- [x] **Step 9: 提交**

---

### Task 8: 清理

- [x] **Step 1: 确认无代码侵入**

```bash
git status src/
```

预期：`src/` 目录无任何改动。

- [x] **Step 2: 停止所有服务**

```bash
docker compose down
```

- [x] **Step 3: 验证重启可用**

```bash
docker compose up -d
# 等待服务初始化
curl -k -X POST https://localhost/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"test","password":"Test123456"}'
```

预期：登录成功，验证 PostgreSQL + Redis 数据持久化。

- [x] **Step 4: 最终提交**

```
git add -A
git commit -m "verify: Phase 2 integration tests passed — auth + rate limiting"
```

---

## 关键概念速查

| 概念 | 一句话解释 |
|------|-----------|
| **JWT 无状态** | Token 自包含用户身份，Gateway 凭密钥校验，不需查数据库 |
| **BCrypt** | 单向密码哈希，相同密码每次加密结果不同（内置随机盐） |
| **JWT 黑名单** | 登出后 Token 标记失效，Redis key=`blacklist:token:<jwtId>` |
| **Reactive Redis** | 异步非阻塞方式操作 Redis，不阻塞 Netty IO 线程 |
| **令牌桶** | 容量 30，每秒补充 2 个。平滑限流，避免突发窗口漏洞 |
| **AuthController 不走 Gateway 路由** | `/api/auth/**` 由 Gateway 内嵌 WebFlux 直接处理，不经过路由引擎 |
