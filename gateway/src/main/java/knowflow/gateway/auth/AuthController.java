package knowflow.gateway.auth;

import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import knowflow.gateway.auth.dto.AuthResponse;
import knowflow.gateway.auth.dto.LoginRequest;
import knowflow.gateway.auth.dto.RefreshRequest;
import knowflow.gateway.auth.dto.RegisterRequest;
import lombok.RequiredArgsConstructor;
import reactor.core.publisher.Mono;

import java.util.Map;

@RestController
@RequestMapping("/api/auth")
@RequiredArgsConstructor
public class AuthController {

    private final AuthService authService;

    @PostMapping("/register")
    public Mono<ResponseEntity<?>> register(@RequestBody RegisterRequest req) {
        return authService.register(req)
                .<ResponseEntity<?>>map(ResponseEntity::ok)
                .onErrorResume(e -> Mono.just(
                        ResponseEntity.badRequest()
                                .body(errorBody(e.getMessage()))));
    }

    @PostMapping("/login")
    public Mono<ResponseEntity<?>> login(@RequestBody LoginRequest req) {
        return authService.login(req)
                .<ResponseEntity<?>>map(ResponseEntity::ok)
                .onErrorResume(e -> Mono.just(
                        ResponseEntity.status(HttpStatus.UNAUTHORIZED)
                                .body(errorBody(e.getMessage()))));
    }

    @PostMapping("/refresh")
    public Mono<ResponseEntity<?>> refresh(@RequestBody RefreshRequest req) {
        return authService.refresh(req)
                .<ResponseEntity<?>>map(ResponseEntity::ok)
                .onErrorResume(e -> Mono.just(
                        ResponseEntity.status(HttpStatus.UNAUTHORIZED)
                                .body(errorBody(e.getMessage()))));
    }

    @PostMapping("/logout")
    public Mono<ResponseEntity<Void>> logout(
            @RequestHeader("Authorization") String authHeader,
            @RequestBody(required = false) RefreshRequest req) {
        String accessToken = (authHeader != null && authHeader.startsWith("Bearer "))
                ? authHeader.substring(7) : null;
        String refreshToken = req != null ? req.getRefreshToken() : null;
        return authService.logout(accessToken, refreshToken)
                .thenReturn(ResponseEntity.ok().<Void>build());
    }

    private static Map<String, String> errorBody(String message) {
        return Map.of("error", "unauthorized", "message", message);
    }
}
