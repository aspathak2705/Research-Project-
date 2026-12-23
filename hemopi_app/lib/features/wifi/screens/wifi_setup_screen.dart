import 'package:flutter/material.dart';
import '../../../core/models/wifi_network.dart';
import '../../../core/services/wifi_service.dart';
import '../../../core/services/device_service.dart';
import '../../../shared/widgets/state_view.dart';
import '../../../shared/widgets/clinical_scaffold.dart';
import '../../../shared/widgets/clinical_notice_banner.dart';
import '../../../app/design_tokens.dart';
import '../../../app/routes.dart';

class WifiSetupScreen extends StatefulWidget {
  final WifiService wifiService;
  final DeviceService? deviceService;

  const WifiSetupScreen({
    super.key,
    required this.wifiService,
    this.deviceService,
  });

  @override
  State<WifiSetupScreen> createState() => _WifiSetupScreenState();
}

class _WifiSetupScreenState extends State<WifiSetupScreen> {
  List<WifiNetwork> _networks = [];
  SetupApStatus? _apStatus;
  NetworkConnectivityStatus? _networkStatus;
  bool _isLoading = true;
  String? _connectingSsid;
  String? _errorMessage;

  @override
  void initState() {
    super.initState();
    _scanNetworks();
  }

  Future<void> _scanNetworks() async {
    setState(() {
      _isLoading = true;
      _errorMessage = null;
    });

    final results = await Future.wait([
      widget.wifiService.getAvailableNetworks(),
      widget.wifiService.getSetupApStatus(),
      widget.wifiService.getNetworkStatus(),
    ]);
    if (mounted) {
      setState(() {
        _networks = results[0] as List<WifiNetwork>;
        _apStatus = results[1] as SetupApStatus?;
        _networkStatus = results[2] as NetworkConnectivityStatus?;
        _isLoading = false;
      });
    }
  }

  void _showHiddenNetworkDialog() {
    final ssidController = TextEditingController();
    final passwordController = TextEditingController();
    final pinController = TextEditingController();
    bool obscurePassword = true;
    String? localError;
    final scaffoldMessenger = ScaffoldMessenger.of(context);
    final navigator = Navigator.of(context);

    showDialog(
      context: context,
      barrierDismissible: false,
      builder: (dialogCtx) => StatefulBuilder(
        builder: (context, setDialogState) {
          final isBusy = _connectingSsid == '__hidden__';
          return AlertDialog(
            shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(AppRadii.lg)),
            title: const Text(
              'Join Hidden Wi-Fi Network',
              style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold, color: AppColors.textPrimary),
            ),
            content: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  TextField(
                    controller: ssidController,
                    enabled: !isBusy,
                    decoration: const InputDecoration(
                      labelText: 'Network Name (SSID)',
                      border: OutlineInputBorder(),
                    ),
                  ),
                  const SizedBox(height: AppSpacing.sm),
                  TextField(
                    controller: passwordController,
                    obscureText: obscurePassword,
                    enabled: !isBusy,
                    decoration: InputDecoration(
                      labelText: 'Wi-Fi Password',
                      border: const OutlineInputBorder(),
                      suffixIcon: IconButton(
                        icon: Icon(obscurePassword ? Icons.visibility_off : Icons.visibility),
                        onPressed: () => setDialogState(() => obscurePassword = !obscurePassword),
                      ),
                    ),
                  ),
                  const SizedBox(height: AppSpacing.sm),
                  TextField(
                    controller: pinController,
                    enabled: !isBusy,
                    decoration: const InputDecoration(
                      labelText: 'Device Setup PIN (if required)',
                      border: OutlineInputBorder(),
                    ),
                  ),
                  if (localError != null) ...[
                    const SizedBox(height: AppSpacing.xs),
                    Text(localError!, style: const TextStyle(color: AppColors.statusError, fontSize: 12)),
                  ],
                  if (isBusy) ...[
                    const SizedBox(height: AppSpacing.md),
                    const CircularProgressIndicator(color: AppColors.primary),
                  ],
                ],
              ),
            ),
            actions: [
              TextButton(
                onPressed: isBusy ? null : () => Navigator.pop(dialogCtx),
                child: const Text('Cancel', style: TextStyle(color: AppColors.textMuted)),
              ),
              ElevatedButton(
                onPressed: isBusy
                    ? null
                    : () async {
                        final ssid = ssidController.text.trim();
                        final pw = passwordController.text.trim();
                        final pin = pinController.text.trim();
                        if (ssid.isEmpty) {
                          setDialogState(() => localError = 'Please enter network name.');
                          return;
                        }
                        setDialogState(() {
                          _connectingSsid = '__hidden__';
                          localError = null;
                        });
                        final result = await widget.wifiService.connectToNetwork(
                          ssid,
                          pw,
                          pin: pin.isEmpty ? null : pin,
                          hidden: true,
                        );
                        if (dialogCtx.mounted) Navigator.pop(dialogCtx);
                        if (!mounted) return;
                        setState(() => _connectingSsid = null);
                        if (result.success) {
                          if (result.ipAddress != null && widget.deviceService != null) {
                            widget.deviceService!.setBaseUrl('http://${result.ipAddress}:8000');
                          }
                          final verified = widget.deviceService == null
                              ? true
                              : await widget.deviceService!.validateConnection();
                          if (!mounted) return;
                          if (verified) {
                            scaffoldMessenger.showSnackBar(
                              SnackBar(
                                content: Text('HemoPi connected to $ssid.'),
                                backgroundColor: AppColors.statusSuccess,
                              ),
                            );
                            navigator.pushReplacementNamed(AppRoutes.connectionValidation);
                          } else {
                            setState(() {
                              _errorMessage =
                                  'Wi-Fi joined "$ssid", but HemoPi could not be verified yet. Retry discovery or use Setup AP recovery.';
                            });
                          }
                        } else {
                          setState(() {
                            _errorMessage = 'Could not connect HemoPi to "$ssid": ${result.message}';
                          });
                        }
                      },
                child: const Text('Connect'),
              ),
            ],
          );
        },
      ),
    );
  }

  String _formatSignalLabel(String rawSignal) {
    final val = int.tryParse(rawSignal.replaceAll('%', '')) ?? 0;
    if (val >= 75) return 'Strong';
    if (val >= 45) return 'Medium';
    return 'Weak';
  }

  IconData _getSignalIcon(String rawSignal) {
    final val = int.tryParse(rawSignal.replaceAll('%', '')) ?? 0;
    if (val >= 75) return Icons.wifi_rounded;
    if (val >= 45) return Icons.wifi_2_bar_rounded;
    return Icons.wifi_1_bar_rounded;
  }

  void _showPasswordDialog(WifiNetwork network) {
    final passwordController = TextEditingController();
    bool obscurePassword = true;
    String? localError;

    final scaffoldMessenger = ScaffoldMessenger.of(context);
    final navigator = Navigator.of(context);

    showDialog(
      context: context,
      barrierDismissible: false,
      builder: (dialogCtx) => StatefulBuilder(
        builder: (context, setDialogState) {
          final isBusy = _connectingSsid == network.ssid;

          return AlertDialog(
            shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(AppRadii.lg)),
            title: Text(
              'Connect HemoPi to\n${network.ssid}',
              style: const TextStyle(fontSize: 18, fontWeight: FontWeight.bold, color: AppColors.textPrimary),
            ),
            content: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  'Wi-Fi credentials are securely saved on the HemoPi instrument so it reconnects automatically on every power up.',
                  style: TextStyle(fontSize: 13, color: AppColors.textSecondary, height: 1.4),
                ),
                const SizedBox(height: AppSpacing.md),
                if (network.isSecured) ...[
                  TextField(
                    controller: passwordController,
                    obscureText: obscurePassword,
                    enabled: !isBusy,
                    decoration: InputDecoration(
                      labelText: 'Wi-Fi Password',
                      border: const OutlineInputBorder(),
                      suffixIcon: IconButton(
                        icon: Icon(obscurePassword ? Icons.visibility_off : Icons.visibility),
                        onPressed: () {
                          setDialogState(() => obscurePassword = !obscurePassword);
                        },
                      ),
                    ),
                  ),
                  if (localError != null) ...[
                    const SizedBox(height: AppSpacing.xs),
                    Text(
                      localError!,
                      style: const TextStyle(color: AppColors.statusError, fontSize: 12),
                    ),
                  ],
                ],
                if (isBusy) ...[
                  const SizedBox(height: AppSpacing.md),
                  const Center(
                    child: Column(
                      children: [
                        CircularProgressIndicator(color: AppColors.primary),
                        SizedBox(height: AppSpacing.xs),
                        Text(
                          'Applying network credentials to HemoPi…',
                          style: TextStyle(fontSize: 12, color: AppColors.textMuted),
                        ),
                      ],
                    ),
                  ),
                ],
              ],
            ),
            actions: [
              TextButton(
                onPressed: isBusy ? null : () => Navigator.pop(dialogCtx),
                child: const Text('Cancel', style: TextStyle(color: AppColors.textMuted)),
              ),
              ElevatedButton(
                style: ElevatedButton.styleFrom(minimumSize: const Size(100, 42)),
                onPressed: isBusy
                    ? null
                    : () async {
                        final pw = passwordController.text.trim();
                        if (network.isSecured && pw.isEmpty) {
                          setDialogState(() => localError = 'Please enter password.');
                          return;
                        }

                        setDialogState(() {
                          _connectingSsid = network.ssid;
                          localError = null;
                        });

                        try {
                          final result = await widget.wifiService.connectToNetwork(
                            network.ssid,
                            pw,
                          );

                          if (dialogCtx.mounted) {
                            Navigator.pop(dialogCtx);
                          }

                          if (!mounted) return;
                          setState(() => _connectingSsid = null);

                          if (result.success) {
                            // If new IP returned, update base URL and trigger discovery
                            if (result.ipAddress != null && widget.deviceService != null) {
                              widget.deviceService!.setBaseUrl('http://${result.ipAddress}:8000');
                            }

                            scaffoldMessenger.showSnackBar(
                              SnackBar(
                                content: Text('HemoPi joining ${network.ssid}… Reconnecting…'),
                                backgroundColor: AppColors.statusSuccess,
                              ),
                            );
                            navigator.pushReplacementNamed(
                              AppRoutes.connectionValidation,
                            );
                          } else {
                            setState(() {
                              _errorMessage =
                                  'Could not connect HemoPi to "${network.ssid}": ${result.message}';
                            });
                          }
                        } catch (e) {
                          if (dialogCtx.mounted) {
                            Navigator.pop(dialogCtx);
                          }
                          if (!mounted) return;
                          setState(() {
                            _connectingSsid = null;
                            _errorMessage =
                                'Connection request failed. Ensure HemoPi is powered and in range.';
                          });
                        }
                      },
                child: const Text('Connect'),
              ),
            ],
          );
        },
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return ClinicalScaffold(
      appBar: AppBar(
        title: const Text('Instrument Wi-Fi Setup'),
        actions: [
          IconButton(
            icon: const Icon(Icons.refresh_rounded),
            tooltip: 'Rescan Networks',
            onPressed: _isLoading ? null : _scanNetworks,
          ),
        ],
      ),
      body: Column(
        children: [
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md, vertical: AppSpacing.sm),
            child: Column(
              children: [
                const ClinicalNoticeBanner.info(
                  title: 'Local Wi-Fi Network',
                  message:
                      'Connect HemoPi to any compatible Wi-Fi (home, hospital, office, or phone hotspot). Internet access is not required for local measurements.',
                ),
                if (_networkStatus != null) ...[
                  const SizedBox(height: AppSpacing.xs),
                  Card(
                    child: Padding(
                      padding: const EdgeInsets.all(AppSpacing.sm),
                      child: Wrap(
                        spacing: AppSpacing.sm,
                        runSpacing: 4,
                        children: [
                          _StatusChip(label: 'Wi-Fi', ok: _networkStatus!.wifiLinkConnected),
                          _StatusChip(label: 'IP Assigned', ok: _networkStatus!.ipAssigned),
                          _StatusChip(label: 'Backend', ok: _networkStatus!.backendReachable),
                          _StatusChip(
                            label: _networkStatus!.internetAvailable == true
                                ? 'Internet'
                                : 'Internet (Optional)',
                            ok: _networkStatus!.internetAvailable == true,
                          ),
                        ],
                      ),
                    ),
                  ),
                ],
                if (_apStatus != null) ...[
                  const SizedBox(height: AppSpacing.xs),
                  Card(
                    child: Padding(
                      padding: const EdgeInsets.all(AppSpacing.sm),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            _apStatus!.apActive
                                ? 'Setup AP Active (${_apStatus!.security})'
                                : (_apStatus!.apEnabled
                                    ? 'Setup AP Standby (${_apStatus!.security})'
                                    : 'Setup AP Disabled'),
                            style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 13),
                          ),
                          const SizedBox(height: 2),
                          Text(
                            _apStatus!.apActive && _apStatus!.apIp != null
                                ? 'Connect phone to ${_apStatus!.ssidPrefix}* and open ${_apStatus!.apIp}.'
                                : 'If Wi-Fi provisioning fails, HemoPi keeps the protected setup AP available for recovery.',
                            style: const TextStyle(fontSize: 12, color: AppColors.textSecondary),
                          ),
                        ],
                      ),
                    ),
                  ),
                ],
                Align(
                  alignment: Alignment.centerRight,
                  child: TextButton.icon(
                    onPressed: _showHiddenNetworkDialog,
                    icon: const Icon(Icons.add_circle_outline_rounded, size: 18),
                    label: const Text('Join Hidden Network'),
                  ),
                ),
              ],
            ),
          ),
          if (_errorMessage != null)
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md, vertical: AppSpacing.xs),
              child: Container(
                padding: const EdgeInsets.all(AppSpacing.sm),
                decoration: BoxDecoration(
                  color: AppColors.statusErrorBg,
                  borderRadius: BorderRadius.circular(AppRadii.sm),
                  border: Border.all(color: AppColors.statusErrorBorder),
                ),
                child: Row(
                  children: [
                    const Icon(Icons.error_outline_rounded, color: AppColors.statusError, size: 20),
                    const SizedBox(width: AppSpacing.xs),
                    Expanded(
                      child: Text(
                        _errorMessage!,
                        style: const TextStyle(color: Color(0xFF991B1B), fontSize: 13),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          Expanded(
            child: _isLoading
                ? const Center(
                    child: Column(
                      mainAxisAlignment: MainAxisAlignment.center,
                      children: [
                        CircularProgressIndicator(color: AppColors.primary),
                        SizedBox(height: AppSpacing.md),
                        Text('Scanning available networks on HemoPi…', style: TextStyle(color: AppColors.textMuted)),
                      ],
                    ),
                  )
                : _networks.isEmpty
                    ? SingleChildScrollView(
                        child: StateView(
                          icon: Icons.wifi_find_rounded,
                          title: 'No Wi-Fi Networks Detected',
                          description:
                              'Ensure the HemoPi instrument is powered on and within range of your Wi-Fi router or hotspot.',
                          actionLabel: 'Scan Again',
                          onAction: _scanNetworks,
                        ),
                      )
                    : ListView.separated(
                        padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md, vertical: AppSpacing.xs),
                        itemCount: _networks.length,
                        separatorBuilder: (_, _) => const SizedBox(height: AppSpacing.xs),
                        itemBuilder: (context, index) {
                          final net = _networks[index];
                          final signalLabel = _formatSignalLabel(net.signalStrength);
                          final signalIcon = _getSignalIcon(net.signalStrength);

                          return Card(
                            child: ListTile(
                              contentPadding: const EdgeInsets.symmetric(horizontal: AppSpacing.md, vertical: 4),
                              leading: Icon(signalIcon, color: AppColors.primary),
                              title: Row(
                                children: [
                                  Expanded(
                                    child: Text(
                                      net.ssid,
                                      style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 15, color: AppColors.textPrimary),
                                      overflow: TextOverflow.ellipsis,
                                    ),
                                  ),
                                  if (net.isSecured)
                                    const Padding(
                                      padding: EdgeInsets.only(left: 6.0),
                                      child: Icon(Icons.lock_outline_rounded, size: 16, color: AppColors.textMuted),
                                    ),
                                ],
                              ),
                              subtitle: Text(
                                '$signalLabel signal (${net.signalStrength})',
                                style: const TextStyle(fontSize: 12, color: AppColors.textMuted),
                              ),
                              trailing: ElevatedButton(
                                style: ElevatedButton.styleFrom(
                                  minimumSize: const Size(80, 36),
                                  padding: const EdgeInsets.symmetric(horizontal: 14),
                                ),
                                onPressed: _connectingSsid != null ? null : () => _showPasswordDialog(net),
                                child: const Text('Connect', style: TextStyle(fontSize: 13)),
                              ),
                            ),
                          );
                        },
                      ),
          ),
        ],
      ),
    );
  }
}

class _StatusChip extends StatelessWidget {
  final String label;
  final bool ok;

  const _StatusChip({required this.label, required this.ok});

  @override
  Widget build(BuildContext context) {
    return Chip(
      avatar: Icon(
        ok ? Icons.check_circle_rounded : Icons.info_outline_rounded,
        size: 16,
        color: ok ? AppColors.statusSuccess : AppColors.textMuted,
      ),
      label: Text(label, style: const TextStyle(fontSize: 11)),
      visualDensity: VisualDensity.compact,
    );
  }
}
