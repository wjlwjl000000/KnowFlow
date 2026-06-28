package knowflow.gateway.config;

import io.micrometer.core.instrument.config.MeterFilter;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/**
 * Prometheus 指标质量控制。
 * <p>
 * 问题：Gateway 路由 /api/ask/{request_id}/events 中 request_id 是动态值，
 * 每个唯一 request_id 产生一个时间序列 → 高基数爆炸 → Prometheus OOM。
 * <p>
 * 解决：将 URI 中数字/动态段替换为占位符，聚合同类请求。
 * 同时过滤 /actuator/health 噪音，避免健康检查请求污染 HTTP 指标。
 */
@Configuration
public class MetricsConfig {

    @Bean
    public MeterFilter uriNormalizationFilter() {
        // 将 URI 中数字/动态段替换为占位符，聚合同类请求避免高基数爆炸
        // 注：Micrometer 1.12.x 的 replaceTagValues 第三个参数是 String varargs（精确匹配值），
        // 省略第三个参数则对所有值执行替换
        return MeterFilter.replaceTagValues(
                "uri",
                uri -> uri.replaceAll("/\\d+", "/{id}")
                        .replaceAll("/[a-f0-9-]{32,}", "/{uuid}")
        );
    }

    @Bean
    public MeterFilter ignoreHealthFilter() {
        // 过滤 /actuator/health 噪音，避免健康检查请求污染 HTTP 指标
        return MeterFilter.deny(id ->
                id.getName().equals("http.server.requests") &&
                        "/actuator/health".equals(id.getTag("uri"))
        );
    }
}
