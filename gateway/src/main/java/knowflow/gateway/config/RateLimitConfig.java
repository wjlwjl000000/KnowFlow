package knowflow.gateway.config;

import org.springframework.cloud.gateway.filter.ratelimit.KeyResolver;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import reactor.core.publisher.Mono;

/**
 * 限流 Key 解析器。
 *
 * 策略：优先按 userId（由 JwtAuthFilter 注入 X-User-Id 请求头），
 *       未认证用户退而按客户端 IP。
 *
 * 效果：每个认证用户拥有独立的令牌桶，彼此隔离。
 */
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
