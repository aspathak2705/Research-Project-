import 'package:flutter/foundation.dart';
import '../../core/network/api_client.dart';

class StaffSession {
  final String staffId;
  final String role; // 'admin' | 'research_staff' | 'lab_verifier'
  final DateTime expiresAt;

  const StaffSession({
    required this.staffId,
    required this.role,
    required this.expiresAt,
  });

  bool get isExpired => DateTime.now().isAfter(expiresAt);
  bool get isAdmin => role == 'admin';
  bool get canVerifyOrCorrect => role == 'admin' || role == 'lab_verifier';
  bool get canSubmitLab => role == 'admin' || role == 'research_staff' || role == 'lab_verifier';
}

class AuthLoginResult {
  final bool success;
  final String? errorCode;
  final String? message;
  final StaffSession? session;

  const AuthLoginResult({
    required this.success,
    this.errorCode,
    this.message,
    this.session,
  });
}

abstract class AuthService {
  ValueListenable<StaffSession?> get sessionNotifier;
  StaffSession? get currentSession;
  Future<AuthLoginResult> login(String staffId, String password);
  Future<StaffSession?> refreshIdentity();
  Future<void> logout();
}

/// Safe in-memory bearer-token session manager backed by /api/auth/*.
/// Never persists passwords, never logs credentials/tokens, never falls back to shared PIN.
class HttpAuthService implements AuthService {
  final ApiClient apiClient;
  final ValueNotifier<StaffSession?> _session = ValueNotifier(null);

  HttpAuthService({required this.apiClient});

  @override
  ValueListenable<StaffSession?> get sessionNotifier => _session;

  @override
  StaffSession? get currentSession {
    final s = _session.value;
    if (s != null && s.isExpired) {
      apiClient.clearAuthToken();
      _session.value = null;
      return null;
    }
    return s;
  }

  @override
  Future<AuthLoginResult> login(String staffId, String password) async {
    try {
      final res = await apiClient.post('/api/auth/login', {
        'staff_id': staffId.trim(),
        'password': password,
      });
      if (res is Map<String, dynamic> && res['access_token'] is String) {
        final token = res['access_token'] as String;
        final expSec = (res['expires_at'] as num?)?.toDouble() ?? 0.0;
        final session = StaffSession(
          staffId: res['staff_id']?.toString() ?? '',
          role: res['role']?.toString() ?? '',
          expiresAt: DateTime.fromMillisecondsSinceEpoch((expSec * 1000).round()),
        );
        apiClient.setAuthToken(token);
        _session.value = session;
        return AuthLoginResult(success: true, session: session);
      }
      return const AuthLoginResult(
        success: false,
        errorCode: 'INVALID_RESPONSE',
        message: 'Unexpected login response from HemoPi.',
      );
    } on ApiException catch (e) {
      apiClient.clearAuthToken();
      _session.value = null;
      if (e.type == ApiExceptionType.unauthorized) {
        return const AuthLoginResult(
          success: false,
          errorCode: 'INVALID_CREDENTIALS',
          message: 'Invalid staff ID or password.',
        );
      }
      if (e.statusCode == 429) {
        return const AuthLoginResult(
          success: false,
          errorCode: 'RATE_LIMITED',
          message: 'Too many failed login attempts. Try again shortly.',
        );
      }
      return const AuthLoginResult(
        success: false,
        errorCode: 'BACKEND_UNAVAILABLE',
        message: 'Cannot reach HemoPi authentication service.',
      );
    } catch (_) {
      apiClient.clearAuthToken();
      _session.value = null;
      return const AuthLoginResult(
        success: false,
        errorCode: 'LOGIN_ERROR',
        message: 'Authentication failed.',
      );
    }
  }

  @override
  Future<StaffSession?> refreshIdentity() async {
    if (!apiClient.hasAuthToken) {
      _session.value = null;
      return null;
    }
    try {
      final res = await apiClient.get('/api/auth/me');
      if (res is Map<String, dynamic>) {
        final expSec = (res['expires_at'] as num?)?.toDouble() ?? 0.0;
        final session = StaffSession(
          staffId: res['staff_id']?.toString() ?? '',
          role: res['role']?.toString() ?? '',
          expiresAt: DateTime.fromMillisecondsSinceEpoch((expSec * 1000).round()),
        );
        _session.value = session;
        return session;
      }
    } on ApiException catch (e) {
      if (e.type == ApiExceptionType.unauthorized) {
        apiClient.clearAuthToken();
        _session.value = null;
      }
    } catch (_) {}
    return null;
  }

  @override
  Future<void> logout() async {
    try {
      if (apiClient.hasAuthToken) {
        await apiClient.post('/api/auth/logout', {});
      }
    } catch (_) {
      // Clear local session even if backend is temporarily unreachable
    } finally {
      apiClient.clearAuthToken();
      _session.value = null;
    }
  }
}
