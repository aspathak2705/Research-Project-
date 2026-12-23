import '../models/wifi_network.dart';
import '../network/api_client.dart';

class SetupApStatus {
  final bool apEnabled;
  final bool apActive;
  final String? apIp;
  final String ssidPrefix;
  final String security;

  const SetupApStatus({
    required this.apEnabled,
    required this.apActive,
    this.apIp,
    this.ssidPrefix = 'HemoPi-Setup-',
    this.security = 'WPA2-PSK',
  });
}

class NetworkConnectivityStatus {
  final String status;
  final String mode;
  final String? ipAddress;
  final String? ssid;
  final bool wifiLinkConnected;
  final bool ipAssigned;
  final bool backendReachable;
  final bool? internetAvailable;
  final bool apActive;

  const NetworkConnectivityStatus({
    required this.status,
    required this.mode,
    this.ipAddress,
    this.ssid,
    this.wifiLinkConnected = false,
    this.ipAssigned = false,
    this.backendReachable = true,
    this.internetAvailable,
    this.apActive = false,
  });
}

class WifiConnectResult {
  final bool success;
  final String code;
  final String message;
  final String? ipAddress;

  const WifiConnectResult({
    required this.success,
    required this.code,
    required this.message,
    this.ipAddress,
  });
}

abstract class WifiService {
  Future<List<WifiNetwork>> getAvailableNetworks();
  Future<WifiConnectResult> connectToNetwork(
    String ssid,
    String password, {
    String? pin,
    bool hidden = false,
  });
  Future<SetupApStatus?> getSetupApStatus() async => null;
  Future<NetworkConnectivityStatus?> getNetworkStatus() async => null;
}

class HttpWifiService implements WifiService {
  final ApiClient apiClient;

  HttpWifiService({ApiClient? client}) : apiClient = client ?? ApiClient();

  @override
  Future<SetupApStatus?> getSetupApStatus() async {
    try {
      final res = await apiClient.get('/api/network/ap/status');
      if (res is Map<String, dynamic>) {
        return SetupApStatus(
          apEnabled: res['ap_enabled'] == true,
          apActive: res['ap_active'] == true,
          apIp: res['ap_ip']?.toString(),
          ssidPrefix: res['ssid_prefix']?.toString() ?? 'HemoPi-Setup-',
          security: res['security']?.toString() ?? 'WPA2-PSK',
        );
      }
    } catch (_) {}
    return null;
  }

  @override
  Future<NetworkConnectivityStatus?> getNetworkStatus() async {
    try {
      final res = await apiClient.get('/api/network/status');
      if (res is Map<String, dynamic>) {
        return NetworkConnectivityStatus(
          status: res['status']?.toString() ?? res['connection_state']?.toString() ?? 'UNKNOWN',
          mode: res['mode']?.toString() ?? 'offline',
          ipAddress: res['ip_address']?.toString(),
          ssid: res['ssid']?.toString(),
          wifiLinkConnected: res['wifi_link_connected'] == true,
          ipAssigned: res['ip_assigned'] == true,
          backendReachable: res['backend_reachable'] != false,
          internetAvailable: res['internet_available'] is bool ? res['internet_available'] as bool : null,
          apActive: res['hotspot_active'] == true,
        );
      }
    } catch (_) {}
    return null;
  }

  @override
  Future<List<WifiNetwork>> getAvailableNetworks() async {
    try {
      final res = await apiClient.get('/api/network/wifi');
      if (res != null && res['networks'] is List) {
        final List networksJson = res['networks'];
        final networks = networksJson.map((n) {
          return WifiNetwork(
            ssid: n['ssid'] ?? 'Unknown',
            signalStrength: '${n['signal_strength'] ?? 0}%',
            isSecured: n['secured'] ?? true,
          );
        }).toList();

        // Sort by signal strength descending
        networks.sort((a, b) {
          final sA = int.tryParse(a.signalStrength.replaceAll('%', '')) ?? 0;
          final sB = int.tryParse(b.signalStrength.replaceAll('%', '')) ?? 0;
          return sB.compareTo(sA);
        });

        return networks;
      }
    } catch (_) {}
    return [];
  }

  @override
  Future<WifiConnectResult> connectToNetwork(
    String ssid,
    String password, {
    String? pin,
    bool hidden = false,
  }) async {
    try {
      final Map<String, dynamic> body = {
        'ssid': ssid,
        'password': password,
        'hidden': hidden,
      };
      if (pin != null && pin.trim().isNotEmpty) {
        body['pin'] = pin.trim();
      }

      final res = await apiClient.post('/api/network/wifi/connect', body);

      if (res != null) {
        final status = res['status'] ?? 'error';
        final code = res['code'] ?? 'UNKNOWN';
        final message = res['message'] ?? (status == 'ok' ? 'Connected' : 'Connection failed');
        final ip = res['ip_address'];

        if (status == 'ok') {
          return WifiConnectResult(
            success: true,
            code: code,
            message: message,
            ipAddress: ip,
          );
        } else {
          String userMsg;
          if (code == 'UNAUTHORIZED') {
            userMsg = 'Invalid device setup PIN. Check the code on the HemoPi label.';
          } else if (code == 'INVALID_CREDENTIALS') {
            userMsg = 'Incorrect Wi-Fi password. Check credentials and try again.';
          } else if (code == 'DHCP_LEASE_MISSING') {
            userMsg = 'Connected to Wi-Fi but no IP address was assigned. HemoPi kept setup AP recovery available.';
          } else if (code == 'SSID_NOT_FOUND') {
            userMsg = 'Wi-Fi network was not found or out of range.';
          } else if (code == 'CONNECTION_TIMEOUT') {
            userMsg = 'Connection timed out. Move closer to router or try again.';
          } else {
            userMsg = 'Unable to connect to this Wi-Fi network.';
          }

          return WifiConnectResult(
            success: false,
            code: code,
            message: userMsg,
            ipAddress: null,
          );
        }
      }
    } catch (e) {
      return const WifiConnectResult(
        success: false,
        code: 'NETWORK_ERROR',
        message: 'Could not communicate with HemoPi setup service.',
      );
    }

    return const WifiConnectResult(
      success: false,
      code: 'FAILED',
      message: 'Failed to configure Wi-Fi on HemoPi.',
    );
  }
}
