# Java Gateway Phase 1 — 最简网关通路 实施计划

> **Status:** ✅ 已完成 (2026-06-25)
> **Branch:** `java-implementation`
> **Commits:** `1fe11b3` .. `e924322`

**Goal:** 搭建 Nginx → Gateway → FastAPI 三层网关通路，一条 curl 能打穿全链路，SSE 事件流正常推送，Python 服务零改动。

**Architecture:** Spring Cloud Gateway 做纯路由转发（不鉴权、不限流），Nginx 做 TLS 终止 + 前端托管，Docker Compose 统一编排。Gateway 用 Docker DNS 解析 FastAPI 服务名。

**Tech Stack:** Spring Boot 3.2 + Spring Cloud Gateway 2023.0.0 + Maven + Docker Compose + Nginx alpine

**Spec:** `docs/superpowers/specs/2026-06-20-java-gateway-design.md`

---

## 实际执行偏差

| 计划 | 实际 | 原因 |
|------|------|------|
| Dockerfile.python `FROM python:3.11-slim` | `python:3.10-slim` | 匹配本地 conda 环境 Python 3.10 |
| Dockerfile.gateway 多阶段构建 (maven) | 单阶段复制 jar | 本地用 Windows Maven 构建，Docker 只复制 |
| `docker-compose.yml version: "3.8"` | 去掉 version 属性 | Docker Compose v2 已废弃 |
| FastAPI 环境变量逐个注入 | `env_file: .env` | 更简洁、统一管理 |
| models 未在计划中 | `- E:/E/projects/models:/models` | 本地 ONNX 模型挂载 |
| `configs/config.docker.yaml` 未在计划中 | 新建 Docker 专用配置 | 容器内路径不同于宿主机 |
| pywin32/pyreadline3 兼容未在计划中 | sed 过滤 Windows 专用包 | 跨平台构建 |
| Phoenix endpoint 硬编码 | env var `CONFIG_PATH` + 配置化 | 容器中 phoenix 在宿主机 |
| `PYTHONUTF8=1` 未在计划中 | 添加到 Dockerfile | 中文编码 |

---

## 最终文件清单

```text
KnowFlow/
├── Dockerfile.python              # Python 服务镜像（python:3.10-slim）
├── docker-compose.yml             # 三服务编排 + .env + models volume
├── nginx.conf                     # TLS + 前端 + API 反代 + SSE 支持
├── .dockerignore
├── configs/
│   ├── config.docker.yaml         # Docker 环境配置
│   └── ...
├── certs/                         # SSL 证书
├── gateway/
│   ├── pom.xml
│   ├── Dockerfile.gateway
│   └── src/main/
│       ├── java/knowflow/gateway/GatewayApplication.java
│       └── resources/application.yml
└── requirements.txt               # 依赖版本锁定

---

## 文件结构总览

```
KnowFlow/                                # 项目根目录（已有）
│
├── gateway/                             # 【新建】Java Gateway 项目目录
│   ├── pom.xml                          #   Maven 项目定义 + 依赖声明
│   ├── Dockerfile.gateway               #   Gateway 镜像构建（多阶段）
│   └── src/main/
│       ├── java/knowflow/gateway/
│       │   └── GatewayApplication.java  #   Spring Boot 启动类（~12 行）
│       └── resources/
│           └── application.yml          #   Gateway 路由配置
│
├── Dockerfile.python                    # 【新建】Python FastAPI 服务镜像
├── docker-compose.yml                   # 【新建】三服务编排
├── .dockerignore                        # 【新建】Docker 构建排除规则
├── nginx.conf                           # 【新建】Nginx 反向代理配置
├── certs/                               # 【新建】SSL 证书目录
│   ├── fullchain.pem                    #   自签公钥证书
│   └── privkey.pem                      #   自签私钥
└── .gitignore                           # 【修改】追加 certs/privkey.pem 排除规则
```

---

### Task 1: 创建 Gateway 项目骨架

**Files:**
- Create: `gateway/pom.xml`
- Create: `gateway/src/main/java/knowflow/gateway/GatewayApplication.java`
- Create: `gateway/src/main/resources/application.yml`

- [x] **Step 1: 创建目录结构**

```bash
mkdir -p gateway/src/main/java/knowflow/gateway
mkdir -p gateway/src/main/resources
```

- [ ] **Step 2: 编写 pom.xml**

创建 `gateway/pom.xml`：

```xml
<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0"
         xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
         xsi:schemaLocation="http://maven.apache.org/POM/4.0.0
         https://maven.apache.org/xsd/maven-4.0.0.xsd">

    <modelVersion>4.0.0</modelVersion>

    <groupId>com.knowflow</groupId>
    <artifactId>knowflow-gateway</artifactId>
    <version>1.0.0</version>
    <packaging>jar</packaging>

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
        <!-- Spring Cloud Gateway：路由 + Netty 异步 HTTP -->
        <dependency>
            <groupId>org.springframework.cloud</groupId>
            <artifactId>spring-cloud-starter-gateway</artifactId>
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
            </plugin>
        </plugins>
    </build>
</project>
```

- [ ] **Step 3: 编写 GatewayApplication.java**

创建 `gateway/src/main/java/knowflow/gateway/GatewayApplication.java`：

```java
package knowflow.gateway;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

@SpringBootApplication
public class GatewayApplication {
    public static void main(String[] args) {
        SpringApplication.run(GatewayApplication.class, args);
    }
}
```

- [ ] **Step 4: 编写 application.yml**

创建 `gateway/src/main/resources/application.yml`：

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
          uri: http://fastapi:8000
          predicates:
            - Path=/api/**
          filters:
            - StripPrefix=0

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

- [ ] **Step 5: 验证 Maven 编译通过**

```bash
cd gateway
mvn compile
```

预期输出：`BUILD SUCCESS`

- [ ] **Step 6: 提交**

```bash
git add gateway/pom.xml gateway/src/main/java/knowflow/gateway/GatewayApplication.java gateway/src/main/resources/application.yml
git commit -m "feat: Phase 1 — Gateway project skeleton with routing config"
```

---

### Task 2: 创建 Python FastAPI Dockerfile

**Files:**
- Create: `Dockerfile.python`

- [x] **Step 1: 编写 Dockerfile.python**

创建 `Dockerfile.python`（项目根目录）：

```dockerfile
# =========================================================================
# KnowFlow FastAPI 服务镜像
#
# 基于官方 Python 镜像，安装项目依赖，启动 uvicorn。
# ONNX 模型文件不打包进镜像（通过 volume 挂载或运行时下载）。
# =========================================================================

FROM python:3.11-slim

# 设置工作目录
WORKDIR /app

# 安装系统依赖（chromadb 需要 C++ 运行时库）
RUN apt-get update && apt-get install -y --no-install-recommends \
    libstdc++6 \
    && rm -rf /var/lib/apt/lists/*

# 复制并安装 Python 依赖
COPY pyproject.toml .
RUN pip install --no-cache-dir -e ".[test]"

# 复制源码
COPY src/ src/

# 暴露端口
EXPOSE 8000

# 启动命令
CMD ["python", "-m", "uvicorn", "knowflow.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

- [ ] **Step 2: 构建镜像**

```bash
docker build -t knowflow-fastapi:latest -f Dockerfile.python .
```

预期：镜像构建成功（约 5-10 分钟首次，依赖 pip install ONNX 等包）。

- [ ] **Step 3: 提交**

```bash
git add Dockerfile.python
git commit -m "feat: Phase 1 — Dockerfile.python for FastAPI containerization"
```

---

### Task 3: 创建 Gateway Dockerfile

**Files:**
- Create: `gateway/Dockerfile.gateway`

- [x] **Step 1: 编写 Dockerfile.gateway**

创建 `gateway/Dockerfile.gateway`：

```dockerfile
# =========================================================================
# KnowFlow Gateway 镜像（多阶段构建）
#
# 阶段 1：Maven 编译（带 JDK）
# 阶段 2：运行时（只用 JRE，镜像体积小）
# =========================================================================

# ---------- 阶段 1：构建 ----------
FROM maven:3.9-eclipse-temurin-17-alpine AS builder

WORKDIR /build
COPY pom.xml .
# 先下载依赖（利用 Docker 缓存层，源码变了也能复用依赖下载）
RUN mvn dependency:go-offline -B
COPY src/ src/
RUN mvn package -DskipTests -B

# ---------- 阶段 2：运行 ----------
FROM eclipse-temurin:17-jre-alpine

WORKDIR /app

# 创建非 root 用户（安全最佳实践）
RUN addgroup -S gateway && adduser -S gateway -G gateway
USER gateway

# 从构建阶段复制 jar
COPY --from=builder /build/target/*.jar app.jar

EXPOSE 8080

ENTRYPOINT ["java", "-jar", "app.jar"]
```

- [ ] **Step 2: 构建镜像**

```bash
cd gateway
docker build -t knowflow-gateway:latest -f Dockerfile.gateway .
```

预期：镜像构建成功，最终镜像约 200MB（JRE alpine + Spring Boot jar）。

- [ ] **Step 3: 提交**

```bash
git add gateway/Dockerfile.gateway
git commit -m "feat: Phase 1 — multistage Dockerfile.gateway for Gateway image"
```

---

### Task 4: 创建 Nginx 配置

**Files:**
- Create: `nginx.conf`

- [x] **Step 1: 编写 nginx.conf**

创建 `nginx.conf`（项目根目录）：

```nginx
worker_processes auto;
events {
    worker_connections 1024;
}

http {
    include       mime.types;
    default_type  application/octet-stream;

    # 日志格式：客户端IP + 时间 + 请求行 + 状态码 + 响应大小 + 耗时
    log_format detailed '$remote_addr [$time_local] "$request" '
                       '$status $body_bytes_sent $request_time';
    access_log /var/log/nginx/access.log detailed;

    server {
        listen       443 ssl;
        server_name  localhost;

        # SSL 证书
        ssl_certificate     /etc/nginx/certs/fullchain.pem;
        ssl_certificate_key /etc/nginx/certs/privkey.pem;

        # ---------- 前端页面 ----------
        location / {
            root   /usr/share/nginx/html;
            index  index.html;
            try_files $uri /index.html;
        }

        # ---------- API 转发 ----------
        location /api/ {
            proxy_pass http://gateway:8080;

            proxy_set_header Host $host;
            proxy_set_header X-Real-IP $remote_addr;
            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto https;

            # SSE 关键：关缓冲 + 长超时
            proxy_buffering off;
            proxy_read_timeout 300s;
            proxy_cache off;
        }
    }
}
```

- [ ] **Step 2: 提交**

```bash
git add nginx.conf
git commit -m "feat: Phase 1 — nginx.conf with SSL termination and SSE support"
```

---

### Task 5: 创建 .dockerignore

**Files:**
- Create: `.dockerignore`

- [x] **Step 1: 编写 .dockerignore**

创建 `.dockerignore`（项目根目录）：

```dockerignore
# Python
__pycache__/
*.py[cod]
.pytest_cache/
.ruff_cache/
.mypy_cache/
.venv/
venv/
*.egg-info/

# IDE
.idea/
.vite/

# Git
.git/
.gitignore
.worktrees/

# Docker
Dockerfile*
docker-compose*.yml
.dockerignore

# Data & Storage
storage/
data/
knowledge_base/.index/

# Frontend (Python 镜像不需要)
frontend/
node_modules/

# Tests
tests/
test-results/

# Docs & Config (不需要打包进镜像)
docs/
.claude/
*.md

# Secrets
.env
.env.*
certs/

# Misc
iii.exe
```

- [ ] **Step 2: 提交**

```bash
git add .dockerignore
git commit -m "feat: Phase 1 — .dockerignore to exclude non-runtime files from images"
```

---

### Task 6: 创建自签 SSL 证书

**Files:**
- Create: `certs/fullchain.pem`
- Create: `certs/privkey.pem`
- Modify: `.gitignore`

- [x] **Step 1: 生成自签证书**

```bash
mkdir -p certs
openssl req -x509 -newkey rsa:4096 -keyout certs/privkey.pem -out certs/fullchain.pem -days 365 -nodes -subj "/CN=localhost"
```

预期：`certs/` 目录下生成两个 pem 文件。

- [ ] **Step 2: 确保私钥不入版本控制**

在 `.gitignore` 末尾追加：

```bash
# 追加到 .gitignore
echo "" >> .gitignore
echo "# SSL 私钥（绝对不能提交）" >> .gitignore
echo "certs/privkey.pem" >> .gitignore
```

- [ ] **Step 3: 验证 gitignore 生效**

```bash
git status certs/
```

预期：只显示 `fullchain.pem`（如果 git 已跟踪则只显示新增状态），`privkey.pem` 不出现。

- [ ] **Step 4: 提交**

```bash
git add certs/fullchain.pem .gitignore
git commit -m "feat: Phase 1 — self-signed SSL cert for dev; privkey gitignored"
```

---

### Task 7: 创建 Docker Compose 编排

**Files:**
- Create: `docker-compose.yml`

- [x] **Step 1: 编写 docker-compose.yml**

创建 `docker-compose.yml`（项目根目录）：

```yaml
version: "3.8"

services:

  # ===================================================================
  # FastAPI — Python RAG 服务，零代码改动
  # ===================================================================
  fastapi:
    build:
      context: .
      dockerfile: Dockerfile.python
    container_name: knowflow-fastapi
    ports:
      - "8000:8000"                     # 映射出来，确保可脱离 Java 层独立访问
    environment:
      # 从宿主机 .env 文件传递 LLM API 密钥
      - CHATGPT_API_KEY=${CHATGPT_API_KEY}
      - CHATGPT_BASE_URL=${CHATGPT_BASE_URL}
      - DEEPSEEK_API_KEY=${DEEPSEEK_API_KEY}
      - DEEPSEEK_BASE_URL=${DEEPSEEK_BASE_URL}
    volumes:
      # 挂载知识库和配置目录，修改后无需重建镜像
      - ./knowledge_base:/app/knowledge_base
      - ./configs:/app/configs
    restart: unless-stopped

  # ===================================================================
  # Gateway — Spring Cloud Gateway 路由转发
  # ===================================================================
  gateway:
    build:
      context: ./gateway
      dockerfile: Dockerfile.gateway
    container_name: knowflow-gateway
    ports:
      - "8080:8080"                     # 映射出来方便调试
    depends_on:
      - fastapi
    restart: unless-stopped

  # ===================================================================
  # Nginx — 边缘代理：TLS + 前端 + 反代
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

- [ ] **Step 2: 提交**

```bash
git add docker-compose.yml
git commit -m "feat: Phase 1 — docker-compose.yml wiring Nginx+Gateway+FastAPI"
```

---

### Task 8: 集成验证 — 启动 + 端到端测试

- [x] **Step 1: 确保前端已构建**

```bash
cd frontend && npm install && npm run build
```

预期：`frontend/dist/` 目录生成 HTML/JS/CSS 产物。

如果网络/环境不允许跑 npm，可以先创建占位文件让 Nginx 不报错：

```bash
mkdir -p frontend/dist
echo '<html><body>KnowFlow</body></html>' > frontend/dist/index.html
```

- [ ] **Step 2: 启动全部服务**

```bash
docker compose up -d --build
```

预期：三个容器 `knowflow-fastapi`、`knowflow-gateway`、`knowflow-nginx` 均为 `running`。

```bash
docker compose ps
```

- [ ] **Step 3: 验证路由转发 — POST /api/ask**

```bash
curl -k -X POST https://localhost/api/ask \
  -H "Content-Type: application/json" \
  -d '{"question":"你好"}'
```

预期：HTTP 202，响应体包含 `request_id` 和 `request_status: "running"`。

- [ ] **Step 4: 验证 SSE 事件流**

用上一步返回的 `request_id` 替换 `<request_id>`：

```bash
curl -k -N https://localhost/api/ask/<request_id>/events
```

预期：持续收到 SSE 事件行（`data: {"request_status":"running"...}`），直到 `"request_status":"completed"`。

- [ ] **Step 5: 验证 Python 独立可用（无侵入）**

```bash
# 先确认 FastAPI 端口映射到了宿主机 8000
curl -X POST http://localhost:8000/api/ask \
  -H "Content-Type: application/json" \
  -d '{"question":"你好"}'
```

预期：同样返回 202 + request_id。

- [ ] **Step 6: 验证前端可访问**

```bash
curl -k https://localhost/
```

预期：返回 Vue 打包后的 HTML 页面。

- [ ] **Step 7: 提交**

```bash
git commit --allow-empty -m "verify: Phase 1 integration tests passed — curl through full chain"
```

---

### Task 9: 清理与收尾

- [x] **Step 1: 确认所有容器可正常停止**

```bash
docker compose down
```

预期：三个容器均被停止并删除。

- [ ] **Step 2: 确认容器可重新启动**

```bash
docker compose up -d
# 等 30 秒让服务初始化
sleep 30
curl -k https://localhost/api/ask \
  -H "Content-Type: application/json" \
  -d '{"question":"验证重启后可用"}'
```

预期：同样返回 202。

- [ ] **Step 3: 最终验证 gateways 未引入改动到 Python 源码**

```bash
git status src/
```

预期：`src/` 目录无任何改动。

- [ ] **Step 4: 提交（如有需要）**

```bash
# 如果有任何遗漏的文件
git status
git add -A
git commit -m "chore: Phase 1 cleanup"
```
