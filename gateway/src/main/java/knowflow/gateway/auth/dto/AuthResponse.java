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
