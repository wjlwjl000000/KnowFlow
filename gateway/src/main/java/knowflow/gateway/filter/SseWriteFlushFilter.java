package knowflow.gateway.filter;

import org.springframework.cloud.gateway.filter.GatewayFilterChain;
import org.springframework.cloud.gateway.filter.GlobalFilter;
import org.springframework.cloud.gateway.filter.NettyWriteResponseFilter;
import org.springframework.core.Ordered;
import org.springframework.core.io.buffer.DataBuffer;
import org.springframework.http.MediaType;
import org.springframework.http.server.reactive.ServerHttpResponse;
import org.springframework.http.server.reactive.ServerHttpResponseDecorator;
import org.springframework.stereotype.Component;
import org.springframework.web.server.ServerWebExchange;

import reactor.core.publisher.Flux;
import reactor.core.publisher.Mono;

/**
 * 确保 SSE（text/event-stream）响应每个 chunk 立即 flush 到客户端。
 *
 * Spring Cloud Gateway 的 NettyRoutingFilter 对下游响应使用
 * {@code response.writeWith(bodyFlux)} —— Netty 的 write() 只排入缓冲区，
 * 不保证立即 flush。curl 看起来能工作是因为它一直读到 EOF，
 * 但浏览器的 ReadableStream 依赖 HTTP chunked transfer 的 chunk 边界，
 * 缓冲导致后续 chunk 永远不到达，reader.read() 永久挂起。
 *
 * 本 Filter 在 Content-Type 为 text/event-stream 时将 writeWith 转换为
 * writeAndFlushWith，使每个 DataBuffer 作为一个独立的 flush 单元。
 */
//@Component  -- 保留代码备用，根因在前端 SSE 解析跨 chunk 时 currentEvent 被重置
public class SseWriteFlushFilter implements GlobalFilter, Ordered {

    @Override
    public int getOrder() {
        return NettyWriteResponseFilter.WRITE_RESPONSE_FILTER_ORDER - 1;
    }

    @Override
    public Mono<Void> filter(ServerWebExchange exchange, GatewayFilterChain chain) {
        ServerHttpResponse originalResponse = exchange.getResponse();

        ServerHttpResponseDecorator decorated = new ServerHttpResponseDecorator(originalResponse) {

            @Override
            public Mono<Void> writeWith(
                    org.reactivestreams.Publisher<? extends DataBuffer> body) {

                MediaType contentType = getDelegate().getHeaders().getContentType();

                if (contentType != null && contentType.includes(MediaType.TEXT_EVENT_STREAM)) {
                    getDelegate().getHeaders().set("X-Accel-Buffering", "no");

                    Flux<DataBuffer> fluxBody = Flux.from(body);
                    return super.writeAndFlushWith(
                            fluxBody.map(Mono::just));
                }

                return super.writeWith(body);
            }
        };

        return chain.filter(exchange.mutate().response(decorated).build());
    }
}
