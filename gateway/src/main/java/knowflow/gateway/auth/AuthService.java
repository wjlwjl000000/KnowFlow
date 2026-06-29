package knowflow.gateway.auth;

import java.time.Duration;

import org.springframework.data.redis.core.ReactiveRedisTemplate;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;

import knowflow.gateway.auth.dto.AuthResponse;
import knowflow.gateway.auth.dto.LoginRequest;
import knowflow.gateway.auth.dto.RefreshRequest;
import knowflow.gateway.auth.dto.RegisterRequest;
import lombok.RequiredArgsConstructor;
import reactor.core.publisher.Mono;

@Service
@RequiredArgsConstructor
public class AuthService {

    private final UserRepository userRepo;
    private final PasswordEncoder passwordEncoder;
    private final JwtUtil jwtUtil;
    private final ReactiveRedisTemplate<String, String> redis;

    /** 注册：验重 → 加密密码 → 存 DB → 签发双 token → 存 refresh token */
    public Mono<AuthResponse> register(RegisterRequest req) {
        return Mono.justOrEmpty(userRepo.existsByUsername(req.getUsername()))
                .flatMap(exists -> {
                    if (exists) {
                        return Mono.error(new RuntimeException("用户名已存在"));
                    }
                    UserEntity user = new UserEntity();
                    user.setUsername(req.getUsername());
                    user.setPasswordHash(passwordEncoder.encode(req.getPassword()));
                    return Mono.fromCallable(() -> userRepo.save(user));
                })
                .flatMap(this::issueTokens);
    }

    /** 登录：查用户 → 验密码 → 签发双 token */
    public Mono<AuthResponse> login(LoginRequest req) {
        return Mono.justOrEmpty(userRepo.findByUsername(req.getUsername()))
                .switchIfEmpty(Mono.error(new RuntimeException("用户名或密码错误")))
                .flatMap(user -> {
                    if (!passwordEncoder.matches(req.getPassword(), user.getPasswordHash())) {
                        return Mono.error(new RuntimeException("用户名或密码错误"));
                    }
                    return issueTokens(user);
                });
    }

    /**
     * 刷新：验 refresh token → 验 Redis 中存在 → 删除旧的 → 签发新的
     *
     * 旧 refresh token 删除后不可再用，实现"每次刷新只给一次机会"。
     */
    public Mono<AuthResponse> refresh(RefreshRequest req) {
        if (!jwtUtil.validateToken(req.getRefreshToken())) {
            return Mono.error(new RuntimeException("refresh token 无效或已过期"));
        }

        Long userId = jwtUtil.getUserIdFromToken(req.getRefreshToken());
        String oldTokenId = jwtUtil.getTokenId(req.getRefreshToken());

        return redis.opsForValue().get(redisKeyRefresh(oldTokenId))
                .switchIfEmpty(Mono.error(new RuntimeException("refresh token 已失效")))
                .flatMap(storedUserId -> {
                    if (!storedUserId.equals(userId.toString())) {
                        return Mono.error(new RuntimeException("refresh token 不匹配"));
                    }
                    // 删除旧的 refresh token
                    return redis.opsForValue().delete(redisKeyRefresh(oldTokenId))
                            .then(Mono.fromCallable(() -> {
                                UserEntity user = userRepo.findById(userId).orElse(null);
                                if (user == null) {
                                    throw new RuntimeException("用户不存在");
                                }
                                return user;
                            }))
                            .flatMap(this::issueTokens);
                });
    }

    /**
     * 登出：access token jti 加入黑名单 + 删除 refresh token。
     *
     * 黑名单 TTL = 令牌剩余有效期（到点 Redis 自动清理，不积压）。
     */
    public Mono<Void> logout(String accessToken, String refreshToken) {
        if (accessToken != null && !accessToken.isBlank()) {
            String accessTokenId = jwtUtil.getTokenId(accessToken);
            long ttl = jwtUtil.getRemainingTtl(accessToken);
            redis.opsForValue()
                    .set(redisKeyBlacklist(accessTokenId), "revoked", Duration.ofMillis(ttl))
                    .subscribe();
        }

        if (refreshToken != null && !refreshToken.isBlank()
                && jwtUtil.validateToken(refreshToken)) {
            String refreshTokenId = jwtUtil.getTokenId(refreshToken);
            redis.opsForValue().delete(redisKeyRefresh(refreshTokenId)).subscribe();
        }

        return Mono.empty();
    }

    /** 签发双 token + 存 refresh token → AuthResponse */
    private Mono<AuthResponse> issueTokens(UserEntity user) {
        String accessToken = jwtUtil.generateAccessToken(user.getId());
        String refreshToken = jwtUtil.generateRefreshToken(user.getId());

        return redis.opsForValue()
                .set(redisKeyRefresh(jwtUtil.getTokenId(refreshToken)),
                        user.getId().toString(),
                        Duration.ofMillis(jwtUtil.refreshTokenExpiration))
                .thenReturn(AuthResponse.of(accessToken, refreshToken,
                        jwtUtil.accessTokenExpiration));
    }

    private static String redisKeyBlacklist(String tokenId) {
        return "blacklist:token:" + tokenId;
    }

    private static String redisKeyRefresh(String tokenId) {
        return "refresh:" + tokenId;
    }
}
