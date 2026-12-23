import 'package:flutter/material.dart';
import '../../app/design_tokens.dart';
import '../../shared/widgets/clinical_scaffold.dart';
import '../../shared/widgets/custom_card.dart';
import 'auth_service.dart';

class StaffLoginScreen extends StatefulWidget {
  final AuthService authService;

  const StaffLoginScreen({
    super.key,
    required this.authService,
  });

  @override
  State<StaffLoginScreen> createState() => _StaffLoginScreenState();
}

class _StaffLoginScreenState extends State<StaffLoginScreen> {
  final _staffIdCtrl = TextEditingController();
  final _passwordCtrl = TextEditingController();
  bool _obscure = true;
  bool _isBusy = false;
  String? _error;

  @override
  void dispose() {
    _staffIdCtrl.dispose();
    _passwordCtrl.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    final staffId = _staffIdCtrl.text.trim();
    final password = _passwordCtrl.text;
    if (staffId.isEmpty || password.isEmpty) {
      setState(() => _error = 'Enter both staff ID and password.');
      return;
    }
    setState(() {
      _isBusy = true;
      _error = null;
    });

    final result = await widget.authService.login(staffId, password);
    if (!mounted) return;
    _passwordCtrl.clear();

    if (result.success) {
      Navigator.pop(context, true);
    } else {
      setState(() {
        _isBusy = false;
        _error = result.message ?? 'Sign-in failed.';
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return ClinicalScaffold(
      appBar: AppBar(title: const Text('Staff Sign In')),
      body: SingleChildScrollView(
        padding: const EdgeInsets.all(AppSpacing.md),
        child: CustomCard(
          title: 'Authorized Staff Login',
          subtitle: 'Individual credentials required for laboratory and research writes',
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              TextField(
                controller: _staffIdCtrl,
                enabled: !_isBusy,
                decoration: const InputDecoration(
                  labelText: 'Staff ID',
                  border: OutlineInputBorder(),
                ),
              ),
              const SizedBox(height: AppSpacing.sm),
              TextField(
                controller: _passwordCtrl,
                obscureText: _obscure,
                enabled: !_isBusy,
                decoration: InputDecoration(
                  labelText: 'Password',
                  border: const OutlineInputBorder(),
                  suffixIcon: IconButton(
                    icon: Icon(_obscure ? Icons.visibility_off : Icons.visibility),
                    onPressed: () => setState(() => _obscure = !_obscure),
                  ),
                ),
              ),
              if (_error != null) ...[
                const SizedBox(height: AppSpacing.xs),
                Text(
                  _error!,
                  style: const TextStyle(color: AppColors.statusError, fontSize: 12),
                ),
              ],
              const SizedBox(height: AppSpacing.md),
              ElevatedButton(
                onPressed: _isBusy ? null : _submit,
                child: Text(_isBusy ? 'Signing In…' : 'Sign In'),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
