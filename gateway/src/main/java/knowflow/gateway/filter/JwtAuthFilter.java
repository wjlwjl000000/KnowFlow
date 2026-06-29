package knowflow.gateway.filter;

import java.nio.charset.StandardCharsets;
import java.util.List;

import org.springframework.core.Ordered;
import org.springframework.data.redis.core.ReactiveRedisTemplate;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.server.ServerWebExchange;

import knowflow.gateway.auth.JwtUtil;
import lombok.extern.slf4j.Slf4j;
import reactor.core.publisher.Mono;

import org.springframework.cloud.gateway.filter.GatewayFilterChain;
import org.springframework.cloud.gateway.filter.GlobalFilter;

/**
 * JWT 鉴权全局过滤器。
 *
 * 过滤逻辑：
 *   1. 路径在白名单？(/api/auth/**, /api/health) → 放行
 *   2. Authorization: Bearer <token> 存在？ → 不存在 → 401
 *   3. Token 签名正确且未过期？ → 不合法 → 401
 *   4. Token 的 jti 在 Redis 黑名单中？ → 是 → 401
 *   5. 全部通过 → 注入 X-User-Id 请求头 → 放行
 */
@Slf4j
@Component
public class JwtAuthFilter implements GlobalFilter, Ordered {

    private static final List<String> PUBLIC_PATHS = List.of(
            "/api/auth/login",
            "/api/auth/register",
            "/api/auth/refresh",
            "/api/health");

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

        String token = authHeader.substring(7);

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
                    ServerWebExchange mutated = exchange.mutate()
                            .request(r -> r.header("X-User-Id", userId.toString()))
                            .build();

                    log.debug("Auth OK: userId={}, path={}", userId, path);
                    return chain.filter(mutated);
                });
    }

    private boolean isPublicPath(String path) {
        return PUBLIC_PATHS.stream().anyMatch(path::equals);
    }

    private Mono<Void> respond401(ServerWebExchange exchange, String message) {
        exchange.getResponse().setStatusCode(HttpStatus.UNAUTHORIZED);
        exchange.getResponse().getHeaders().setContentType(MediaType.APPLICATION_JSON);
        String body = String.format(
                "{\"error\":\"unauthorized\",\"message\":\"%s\"}", message);
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        return exchange.getResponse()
                .writeWith(Mono.fromSupplier(
                        () -> exchange.getResponse().bufferFactory().wrap(bytes)));
    }

    @Override
    public int getOrder() {
        return -1;
    }
}
