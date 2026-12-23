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

abstract class ResearchService {
  Future<ResearchModelStatus> getModelStatus();
  Future<PilotPredictionResult> getSessionPrediction(String sessionId);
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
