package knowflow.gateway.auth;

import io.jsonwebtoken.Claims;
import io.jsonwebtoken.JwtException;
import io.jsonwebtoken.Jwts;
import io.jsonwebtoken.security.Keys;
import java.nio.charset.StandardCharsets;
import java.util.Date;
import java.util.UUID;
import javax.crypto.SecretKey;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

/**
 * JWT 工具类：签发、校验、解析。
 *
 * 三个核心方法：
 *   generateAccessToken(userId)  → 签一个新的 15 分钟访问令牌
 *   validateToken(token)         → 校验签名和过期
 *   getUserIdFromToken(token)    → 从令牌载荷中提取用户 ID
 */
@Component
public class JwtUtil {

    private final SecretKey secretKey;

    public JwtUtil(@Value("${app.jwt.secret}") String secret) {
        this.secretKey = Keys.hmacShaKeyFor(secret.getBytes(StandardCharsets.UTF_8));
    }

    @Value("${app.jwt.access-token-expiration}")
    long accessTokenExpiration;

    @Value("${app.jwt.refresh-token-expiration}")
    long refreshTokenExpiration;

    /** 签发访问令牌（15 分钟） */
    public String generateAccessToken(Long userId) {
        Date now = new Date();
        return Jwts.builder()
                .subject(userId.toString())
                .id(UUID.randomUUID().toString())
                .issuedAt(now)
                .expiration(new Date(now.getTime() + accessTokenExpiration))
                .signWith(secretKey)
                .compact();
    }

    /** 签发刷新令牌（7 天） */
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

    /** 从令牌中提取 JWT ID（jti），用于黑名单 */
    public String getTokenId(String token) {
        return parseClaims(token).getId();
    }

    /** 获取令牌剩余有效期（毫秒），用于黑名单 TTL */
    public long getRemainingTtl(String token) {
        Date exp = parseClaims(token).getExpiration();
        long ttl = exp.getTime() - System.currentTimeMillis();
        return Math.max(ttl, 0);
    }

    /** 校验令牌：签名正确 + 未过期 → true */
    public boolean validateToken(String token) {
        try {
            parseClaims(token);
            return true;
        } catch (JwtException e) {
            return false;
        }
    }

    private Claims parseClaims(String token) {
        return Jwts.parser()
                .verifyWith(secretKey)
                .build()
                .parseSignedClaims(token)
                .getPayload();
    }
}
