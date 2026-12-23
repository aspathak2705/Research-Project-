import '../../core/network/api_client.dart';

class ResearchModelStatus {
  final String hbModel;
  final String rbcModel;
  final bool hbActive;
  final bool rbcActive;
  final String disclaimer;

  const ResearchModelStatus({
    required this.hbModel,
    required this.rbcModel,
    required this.hbActive,
    required this.rbcActive,
    required this.disclaimer,
  });
}

class PilotPredictionResult {
  final String status;
  final String message;
  final double? hbEstimate;
  final double? rbcEstimate;
  final String? hbModelVersion;
  final String? rbcModelVersion;
  final String disclaimer;

  const PilotPredictionResult({
    required this.status,
    required this.message,
    this.hbEstimate,
    this.rbcEstimate,
    this.hbModelVersion,
    this.rbcModelVersion,
    required this.disclaimer,
  });
}

class PilotEstimateResult {
  final String status;
  final String? reason;
  final double? hbEstimate;
  final double? rbcEstimate;
  final String? hbEstimatorVersion;
  final String? rbcEstimatorVersion;
  final String sensorQualityStatus;
  final String? estimatedAt;
  final String disclaimer;

  const PilotEstimateResult({
    required this.status,
    this.reason,
    this.hbEstimate,
    this.rbcEstimate,
    this.hbEstimatorVersion,
    this.rbcEstimatorVersion,
    this.sensorQualityStatus = 'UNKNOWN',
    this.estimatedAt,
    required this.disclaimer,
  });
}

abstract class ResearchService {
  Future<ResearchModelStatus> getModelStatus();
  Future<PilotPredictionResult> getSessionPrediction(String sessionId);
  Future<PilotEstimateResult> getPilotEstimate(String sessionId) async => const PilotEstimateResult(
        status: 'PILOT_NOT_CALIBRATED',
        reason: 'NO_SENSOR_TO_LAB_CALIBRATION_EVIDENCE',
        disclaimer: 'Experimental research estimate. Not clinically validated. Not for diagnosis or treatment decisions.',
      );
  Future<bool> submitLaboratoryResult({
    required String sessionId,
    required String anonymisedPatientId,
    double? actualHgb,
    double? actualRbc,
    double? actualMch,
    required String collectedAt,
    required String labSource,
    required String recordedBy,
    String? notes,
  });
}

class HttpResearchService implements ResearchService {
  final ApiClient apiClient;
  static const String defaultDisclaimer =
      'Research-only pilot estimate — not validated for diagnosis or clinical decision-making.';

  HttpResearchService({ApiClient? client}) : apiClient = client ?? ApiClient();

  @override
  Future<ResearchModelStatus> getModelStatus() async {
    try {
      final res = await apiClient.get('/api/research/models/status');
      if (res is Map<String, dynamic>) {
        return ResearchModelStatus(
          hbModel: res['hb_model']?.toString() ?? 'NOT_AVAILABLE',
          rbcModel: res['rbc_model']?.toString() ?? 'NOT_AVAILABLE',
          hbActive: res['hb_active'] == true,
          rbcActive: res['rbc_active'] == true,
          disclaimer: res['disclaimer']?.toString() ?? defaultDisclaimer,
        );
      }
    } catch (_) {}
    return const ResearchModelStatus(
      hbModel: 'NOT_AVAILABLE',
      rbcModel: 'NOT_AVAILABLE',
      hbActive: false,
      rbcActive: false,
      disclaimer: defaultDisclaimer,
    );
  }

  static const String pilotDisclaimer =
      'Experimental research estimate. Not clinically validated. Not for diagnosis or treatment decisions.';

  @override
  Future<PilotEstimateResult> getPilotEstimate(String sessionId) async {
    try {
      final res = await apiClient.get('/api/research/sessions/$sessionId/pilot-estimate');
      if (res is Map<String, dynamic>) {
        return PilotEstimateResult(
          status: res['status']?.toString() ?? 'PILOT_NOT_CALIBRATED',
          reason: res['reason']?.toString(),
          hbEstimate: (res['hb_estimate'] as num?)?.toDouble(),
          rbcEstimate: (res['rbc_estimate'] as num?)?.toDouble(),
          hbEstimatorVersion: res['hb_estimator_version']?.toString(),
          rbcEstimatorVersion: res['rbc_estimator_version']?.toString(),
          sensorQualityStatus: res['sensor_quality_status']?.toString() ?? 'UNKNOWN',
          estimatedAt: res['estimated_at']?.toString(),
          disclaimer: res['disclaimer']?.toString() ?? pilotDisclaimer,
        );
      }
    } catch (_) {}
    return const PilotEstimateResult(
      status: 'PILOT_ESTIMATOR_UNAVAILABLE',
      reason: 'PILOT_SERVICE_UNREACHABLE',
      disclaimer: pilotDisclaimer,
    );
  }

  @override
  Future<PilotPredictionResult> getSessionPrediction(String sessionId) async {
    try {
      final res = await apiClient.get('/api/research/sessions/$sessionId/prediction');
      if (res is Map<String, dynamic>) {
        return PilotPredictionResult(
          status: res['status']?.toString() ?? 'NOT_AVAILABLE',
          message: res['message']?.toString() ??
              'A research prediction is currently unavailable. Sensor acquisition and research data collection can continue.',
          hbEstimate: (res['hb_estimate'] as num?)?.toDouble(),
          rbcEstimate: (res['rbc_estimate'] as num?)?.toDouble(),
          hbModelVersion: res['hb_model_version']?.toString(),
          rbcModelVersion: res['rbc_model_version']?.toString(),
          disclaimer: res['disclaimer']?.toString() ?? defaultDisclaimer,
        );
      }
    } catch (_) {}
    return const PilotPredictionResult(
      status: 'NOT_AVAILABLE',
      message: 'A research prediction is currently unavailable. Sensor acquisition and research data collection can continue.',
      disclaimer: defaultDisclaimer,
    );
  }

  @override
  Future<bool> submitLaboratoryResult({
    required String sessionId,
    required String anonymisedPatientId,
    double? actualHgb,
    double? actualRbc,
    double? actualMch,
    required String collectedAt,
    required String labSource,
    required String recordedBy,
    String? notes,
  }) async {
    try {
      final body = <String, dynamic>{
        'anonymised_patient_id': anonymisedPatientId,
        'collected_at': collectedAt,
        'lab_source': labSource,
        'recorded_by': recordedBy,
        'hb_unit': 'g/dL',
        'rbc_unit': 'x10^12/L',
        'mch_unit': 'pg',
      };
      if (actualHgb != null) body['actual_hgb'] = actualHgb;
      if (actualRbc != null) body['actual_rbc'] = actualRbc;
      if (actualMch != null) body['actual_mch'] = actualMch;
      if (notes != null && notes.trim().isNotEmpty) body['notes'] = notes.trim();
      await apiClient.post('/api/research/sessions/$sessionId/laboratory-results', body);
      return true;
    } catch (_) {
      return false;
    }
  }
}
