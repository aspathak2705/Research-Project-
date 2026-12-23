import 'package:flutter/material.dart';
import '../../app/design_tokens.dart';
import '../../app/routes.dart';
import '../../shared/widgets/clinical_notice_banner.dart';
import '../../shared/widgets/clinical_scaffold.dart';
import '../../shared/widgets/custom_card.dart';
import '../auth/auth_service.dart';
import 'research_service.dart';

class ResearchSessionScreen extends StatefulWidget {
  final String sessionId;
  final String anonymisedPatientId;
  final ResearchService researchService;
  final AuthService? authService;

  const ResearchSessionScreen({
    super.key,
    required this.sessionId,
    required this.anonymisedPatientId,
    required this.researchService,
    this.authService,
  });

  @override
  State<ResearchSessionScreen> createState() => _ResearchSessionScreenState();
}

class _ResearchSessionScreenState extends State<ResearchSessionScreen> {
  PilotEstimateResult? _pilotEstimate;
  PilotPredictionResult? _prediction;
  bool _loading = true;
  bool _submittingLab = false;
  String? _labStatusMessage;

  final _hbCtrl = TextEditingController();
  final _rbcCtrl = TextEditingController();
  final _mchCtrl = TextEditingController();
  final _sourceCtrl = TextEditingController();
  final _staffCtrl = TextEditingController();

  @override
  void initState() {
    super.initState();
    _loadPrediction();
  }

  @override
  void dispose() {
    _hbCtrl.dispose();
    _rbcCtrl.dispose();
    _mchCtrl.dispose();
    _sourceCtrl.dispose();
    _staffCtrl.dispose();
    super.dispose();
  }

  Future<void> _loadPrediction() async {
    final results = await Future.wait([
      widget.researchService.getPilotEstimate(widget.sessionId),
      widget.researchService.getSessionPrediction(widget.sessionId),
    ]);
    if (!mounted) return;
    setState(() {
      _pilotEstimate = results[0] as PilotEstimateResult;
      _prediction = results[1] as PilotPredictionResult;
      _loading = false;
    });
  }

  Future<void> _submitLab() async {
    final hb = double.tryParse(_hbCtrl.text.trim());
    final rbc = double.tryParse(_rbcCtrl.text.trim());
    final mch = double.tryParse(_mchCtrl.text.trim());
    final source = _sourceCtrl.text.trim();
    final staff = _staffCtrl.text.trim();

    if (hb == null && rbc == null && mch == null) {
      setState(() => _labStatusMessage = 'Enter at least one laboratory value.');
      return;
    }
    if (source.isEmpty || staff.isEmpty) {
      setState(() => _labStatusMessage = 'Laboratory source and staff name/ID are required.');
      return;
    }

    setState(() {
      _submittingLab = true;
      _labStatusMessage = null;
    });

    final ok = await widget.researchService.submitLaboratoryResult(
      sessionId: widget.sessionId,
      anonymisedPatientId: widget.anonymisedPatientId,
      actualHgb: hb,
      actualRbc: rbc,
      actualMch: mch,
      collectedAt: DateTime.now().toUtc().toIso8601String(),
      labSource: source,
      recordedBy: staff,
    );

    if (!mounted) return;
    setState(() {
      _submittingLab = false;
      _labStatusMessage = ok
          ? 'Laboratory reference saved (pending verification).'
          : 'Could not save laboratory reference.';
    });
  }

  Widget _buildAuthCard() {
    final auth = widget.authService;
    if (auth == null) return const SizedBox.shrink();
    final session = auth.currentSession;
    return CustomCard(
      title: session != null ? 'Signed In: ${session.staffId}' : 'Staff Authentication Required',
      subtitle: session != null
          ? 'Role: ${session.role} (backend authoritative)'
          : 'Sign in with individual credentials before submitting or verifying labs',
      trailing: session != null
          ? TextButton(
              onPressed: () async {
                await auth.logout();
                if (mounted) setState(() {});
              },
              child: const Text('Logout'),
            )
          : ElevatedButton(
              style: ElevatedButton.styleFrom(minimumSize: const Size(80, 36)),
              onPressed: () async {
                await Navigator.pushNamed(context, AppRoutes.staffLogin);
                if (mounted) setState(() {});
              },
              child: const Text('Sign In'),
            ),
      child: Text(
        session != null && session.canVerifyOrCorrect
            ? 'Authorized for lab submission, verification, and correction.'
            : (session != null
                ? 'Authorized for lab submission. Verification requires lab_verifier or admin role.'
                : 'No active bearer session.'),
        style: const TextStyle(fontSize: 12, color: AppColors.textSecondary),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final pred = _prediction;
    return ClinicalScaffold(
      appBar: AppBar(title: const Text('Research & Lab Reference')),
      body: _loading
          ? const Center(child: CircularProgressIndicator(color: AppColors.primary))
          : SingleChildScrollView(
              padding: const EdgeInsets.all(AppSpacing.md),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  _buildAuthCard(),
                  if (widget.authService != null) const SizedBox(height: AppSpacing.md),
                  const ClinicalNoticeBanner.gated(
                    title: 'Research-Only Disclaimer',
                    message:
                        'Research-only pilot estimate — not validated for diagnosis or clinical decision-making.',
                  ),
                  const SizedBox(height: AppSpacing.md),
                  CustomCard(
                    title: 'PILOT ESTIMATE — EXPERIMENTAL',
                    subtitle: 'Pathway A • Session: ${widget.sessionId}',
                    child: _pilotEstimate == null || _pilotEstimate!.status != 'PILOT_ESTIMATE_AVAILABLE'
                        ? Text(
                            'Pilot estimation unavailable (${_pilotEstimate?.status ?? "PILOT_NOT_CALIBRATED"}).\n'
                            'Reason: ${_pilotEstimate?.reason ?? "Additional paired sensor-to-lab calibration data is required."}\n'
                            'Experimental research estimate. Not clinically validated. Not for diagnosis or treatment decisions.',
                            style: const TextStyle(color: AppColors.textSecondary, fontSize: 12, height: 1.4),
                          )
                        : Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              if (_pilotEstimate!.hbEstimate != null)
                                Text('Pilot Hb: ${_pilotEstimate!.hbEstimate} g/dL (${_pilotEstimate!.hbEstimatorVersion})'),
                              if (_pilotEstimate!.rbcEstimate != null)
                                Text('Pilot RBC: ${_pilotEstimate!.rbcEstimate} x10^12/L (${_pilotEstimate!.rbcEstimatorVersion})'),
                              Text('Signal Quality: ${_pilotEstimate!.sensorQualityStatus}', style: const TextStyle(fontSize: 12)),
                              const SizedBox(height: AppSpacing.xs),
                              const Text(
                                'Experimental research estimate. Not clinically validated. Not for diagnosis or treatment decisions.',
                                style: TextStyle(fontSize: 11, color: AppColors.textMuted),
                              ),
                            ],
                          ),
                  ),
                  const SizedBox(height: AppSpacing.md),
                  CustomCard(
                    title: 'Validated Research ML Prediction',
                    subtitle: 'Pathway B • Session: ${widget.sessionId}',
                    child: pred == null || pred.status != 'PREDICTION_AVAILABLE'
                        ? Text(
                            pred?.message ??
                                'A research prediction is currently unavailable. Sensor acquisition and research data collection can continue.',
                            style: const TextStyle(color: AppColors.textSecondary, fontSize: 13),
                          )
                        : Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              if (pred.hbEstimate != null)
                                Text('Estimated Hb: ${pred.hbEstimate} g/dL (${pred.hbModelVersion})'),
                              if (pred.rbcEstimate != null)
                                Text('Estimated RBC: ${pred.rbcEstimate} x10^12/L (${pred.rbcModelVersion})'),
                            ],
                          ),
                  ),
                  const SizedBox(height: AppSpacing.md),
                  CustomCard(
                    title: 'Verified Laboratory Reference Entry',
                    subtitle: 'Stored separately from sensor estimates',
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        TextField(
                          controller: _hbCtrl,
                          keyboardType: TextInputType.number,
                          decoration: const InputDecoration(labelText: 'Actual Hb (g/dL)'),
                        ),
                        const SizedBox(height: AppSpacing.xs),
                        TextField(
                          controller: _rbcCtrl,
                          keyboardType: TextInputType.number,
                          decoration: const InputDecoration(labelText: 'Actual RBC (x10^12/L)'),
                        ),
                        const SizedBox(height: AppSpacing.xs),
                        TextField(
                          controller: _mchCtrl,
                          keyboardType: TextInputType.number,
                          decoration: const InputDecoration(labelText: 'Actual MCH (pg) — reference only'),
                        ),
                        const SizedBox(height: AppSpacing.xs),
                        TextField(
                          controller: _sourceCtrl,
                          decoration: const InputDecoration(labelText: 'Laboratory / Source Name'),
                        ),
                        const SizedBox(height: AppSpacing.xs),
                        TextField(
                          controller: _staffCtrl,
                          decoration: const InputDecoration(labelText: 'Recorded By (Staff ID)'),
                        ),
                        const SizedBox(height: AppSpacing.md),
                        ElevatedButton(
                          onPressed: _submittingLab ? null : _submitLab,
                          child: Text(_submittingLab ? 'Saving…' : 'Save Laboratory Result'),
                        ),
                        if (_labStatusMessage != null) ...[
                          const SizedBox(height: AppSpacing.xs),
                          Text(_labStatusMessage!, style: const TextStyle(fontSize: 12)),
                        ],
                      ],
                    ),
                  ),
                ],
              ),
            ),
    );
  }
}
