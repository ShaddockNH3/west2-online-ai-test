"""认证、双 Token 轮换防重放、个人信息脱敏、头像上传与 MFA 绑定测试。"""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import httpx
import pyotp

from tests.conftest import register_and_login


async def test_register_login_refresh_and_user_info(client: httpx.AsyncClient) -> None:
    alice = await register_and_login(client, "alice")
    bob = await register_and_login(client, "bob")

    # 重复注册返回 409
    dup = await client.post("/user/register", data={"username": "alice", "password": "secret123"})
    assert dup.status_code == 409

    # ID 必须序列化为 string 且不泄露 password_hash
    me = await client.get("/user/info", headers=alice["headers"])
    assert me.status_code == 200
    me_data = me.json()["data"]
    assert isinstance(me_data["id"], str)
    assert "password_hash" not in me_data
    assert me_data["mfa_enabled"] is False

    # 查他人信息不返回 mfa_enabled
    other = await client.get(f"/user/info?user_id={bob['user_id']}", headers=alice["headers"])
    assert other.status_code == 200
    assert other.json()["data"]["mfa_enabled"] is None

    # Refresh Token 不能冒充 Access Token
    bad = await client.get("/user/info", headers={"Access-Token": alice["refresh_token"]})
    assert bad.status_code == 401

    # 刷新成功，旧 Refresh Token 再次使用被黑名单拒绝
    ref = await client.post("/auth/refresh", headers={"Refresh-Token": alice["refresh_token"]})
    assert ref.status_code == 200
    new_access = ref.json()["data"]["access_token"]
    assert new_access

    reuse = await client.post("/auth/refresh", headers={"Refresh-Token": alice["refresh_token"]})
    assert reuse.status_code == 401


async def test_avatar_upload_and_mfa_flow(client: httpx.AsyncClient) -> None:
    user = await register_and_login(client, "mfa_user")

    # 非法格式拒绝
    bad_ext = await client.put(
        "/user/avatar/upload",
        headers=user["headers"],
        files={"data": ("evil.exe", b"not-image", "application/octet-stream")},
    )
    assert bad_ext.status_code == 400

    # 合法头像上传成功
    ok_up = await client.put(
        "/user/avatar/upload",
        headers=user["headers"],
        files={"data": ("avatar.png", b"\x89PNG\r\n\x1a\nfake", "image/png")},
    )
    assert ok_up.status_code == 200
    assert ok_up.json()["data"]["avatar_url"].startswith("/uploads/avatars/")

    # 获取 MFA 二维码并绑定
    qr = await client.get("/auth/mfa/qrcode", headers=user["headers"])
    assert qr.status_code == 200
    otpauth_url = qr.json()["data"]["otpauth_url"]
    assert qr.json()["data"]["qrcode_base64"].startswith("data:image/png;base64,")
    secret = parse_qs(urlparse(otpauth_url).query)["secret"][0]

    # 错误验证码拒绝
    bad_bind = await client.post("/auth/mfa/bind", headers=user["headers"], data={"code": "000000"})
    assert bad_bind.status_code == 400

    # 正确验证码绑定成功
    valid_code = pyotp.TOTP(secret).now()
    bind = await client.post("/auth/mfa/bind", headers=user["headers"], data={"code": valid_code})
    assert bind.status_code == 200
    assert bind.json()["data"]["mfa_enabled"] is True

    # 启用后不带 MFA 验证码登录被拒
    no_code = await client.post(
        "/user/login", data={"username": "mfa_user", "password": "secret123"}
    )
    assert no_code.status_code == 401

    with_code = await client.post(
        "/user/login",
        data={"username": "mfa_user", "password": "secret123", "code": pyotp.TOTP(secret).now()},
    )
    assert with_code.status_code == 200
