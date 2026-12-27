/// Shared domain models for SpendGuard AI Mobile (aligned with FastAPI /api/v1/*).
library;

class UserProfile {
  final String id;
  final String email;
  final String fullName;
  final String defaultCurrency;

  const UserProfile({
    required this.id,
    required this.email,
    required this.fullName,
    required this.defaultCurrency,
  });

  factory UserProfile.fromJson(Map<String, dynamic> json) => UserProfile(
        id: json['id'] as String,
        email: json['email'] as String,
        fullName: (json['full_name'] as String?) ?? '',
        defaultCurrency: (json['default_currency'] as String?) ?? 'INR',
      );
}

class ReceiptRecord {
  final String id;
  final String originalFilename;
  final String status;
  final String docType;
  final String? merchantName;
  final String? merchantGstin;
  final bool? gstinValid;
  final String? invoiceNumber;
  final String? purchaseDate;
  final String currency;
  final double? taxTotal;
  final double? totalAmount;
  final String category;
  final String? serialNumber;
  final String? warrantyExpiry;
  final String? returnDeadline;
  final double overallConfidence;
  final bool needsReview;
  final bool isVerified;
  final bool isDuplicate;
  final int syncVersion;

  const ReceiptRecord({
    required this.id,
    required this.originalFilename,
    required this.status,
    required this.docType,
    this.merchantName,
    this.merchantGstin,
    this.gstinValid,
    this.invoiceNumber,
    this.purchaseDate,
    required this.currency,
    this.taxTotal,
    this.totalAmount,
    required this.category,
    this.serialNumber,
    this.warrantyExpiry,
    this.returnDeadline,
    required this.overallConfidence,
    required this.needsReview,
    required this.isVerified,
    required this.isDuplicate,
    required this.syncVersion,
  });

  static double? _toDouble(dynamic v) {
    if (v == null) return null;
    if (v is num) return v.toDouble();
    return double.tryParse(v.toString());
  }

  factory ReceiptRecord.fromJson(Map<String, dynamic> json) => ReceiptRecord(
        id: json['id'] as String,
        originalFilename: (json['original_filename'] as String?) ?? 'receipt',
        status: (json['status'] as String?) ?? 'ready',
        docType: (json['doc_type'] as String?) ?? 'purchase',
        merchantName: json['merchant_name'] as String?,
        merchantGstin: json['merchant_gstin'] as String?,
        gstinValid: json['gstin_valid'] as bool?,
        invoiceNumber: json['invoice_number'] as String?,
        purchaseDate: json['purchase_date'] as String?,
        currency: (json['currency'] as String?) ?? 'INR',
        taxTotal: _toDouble(json['tax_total']),
        totalAmount: _toDouble(json['total_amount']),
        category: (json['category'] as String?) ?? 'Other',
        serialNumber: json['serial_number'] as String?,
        warrantyExpiry: json['warranty_expiry'] as String?,
        returnDeadline: json['return_deadline'] as String?,
        overallConfidence: _toDouble(json['overall_confidence']) ?? 0.0,
        needsReview: (json['needs_review'] as bool?) ?? false,
        isVerified: (json['is_verified'] as bool?) ?? false,
        isDuplicate: (json['is_duplicate'] as bool?) ?? false,
        syncVersion: (json['sync_version'] as int?) ?? 1,
      );

  Map<String, dynamic> toJson() => {
        'id': id,
        'original_filename': originalFilename,
        'status': status,
        'doc_type': docType,
        'merchant_name': merchantName,
        'merchant_gstin': merchantGstin,
        'gstin_valid': gstinValid,
        'invoice_number': invoiceNumber,
        'purchase_date': purchaseDate,
        'currency': currency,
        'tax_total': taxTotal,
        'total_amount': totalAmount,
        'category': category,
        'serial_number': serialNumber,
        'warranty_expiry': warrantyExpiry,
        'return_deadline': returnDeadline,
        'overall_confidence': overallConfidence,
        'needs_review': needsReview,
        'is_verified': isVerified,
        'is_duplicate': isDuplicate,
        'sync_version': syncVersion,
      };
}

class ProductRecord {
  final String id;
  final String name;
  final String? brand;
  final String? modelNumber;
  final String? serialNumber;
  final String category;
  final String? purchaseDate;
  final double? purchasePrice;
  final String currency;
  final String? merchantName;
  final String? warrantyExpiry;
  final double totalRepairCost;
  final int syncVersion;

  const ProductRecord({
    required this.id,
    required this.name,
    this.brand,
    this.modelNumber,
    this.serialNumber,
    required this.category,
    this.purchaseDate,
    this.purchasePrice,
    required this.currency,
    this.merchantName,
    this.warrantyExpiry,
    required this.totalRepairCost,
    required this.syncVersion,
  });

  factory ProductRecord.fromJson(Map<String, dynamic> json) => ProductRecord(
        id: json['id'] as String,
        name: (json['name'] as String?) ?? 'Product',
        brand: json['brand'] as String?,
        modelNumber: json['model_number'] as String?,
        serialNumber: json['serial_number'] as String?,
        category: (json['category'] as String?) ?? 'Electronics',
        purchaseDate: json['purchase_date'] as String?,
        purchasePrice: ReceiptRecord._toDouble(json['purchase_price']),
        currency: (json['currency'] as String?) ?? 'INR',
        merchantName: json['merchant_name'] as String?,
        warrantyExpiry: json['warranty_expiry'] as String?,
        totalRepairCost: ReceiptRecord._toDouble(json['total_repair_cost']) ?? 0.0,
        syncVersion: (json['sync_version'] as int?) ?? 1,
      );

  Map<String, dynamic> toJson() => {
        'id': id,
        'name': name,
        'brand': brand,
        'model_number': modelNumber,
        'serial_number': serialNumber,
        'category': category,
        'purchase_date': purchaseDate,
        'purchase_price': purchasePrice,
        'currency': currency,
        'merchant_name': merchantName,
        'warranty_expiry': warrantyExpiry,
        'total_repair_cost': totalRepairCost,
        'sync_version': syncVersion,
      };
}

class QueuedUpload {
  final String id;
  final String filePath;
  final String filename;
  final String docType;
  final String createdAt;

  const QueuedUpload({
    required this.id,
    required this.filePath,
    required this.filename,
    required this.docType,
    required this.createdAt,
  });

  factory QueuedUpload.fromJson(Map<String, dynamic> json) => QueuedUpload(
        id: json['id'] as String,
        filePath: json['file_path'] as String,
        filename: json['filename'] as String,
        docType: (json['doc_type'] as String?) ?? 'purchase',
        createdAt: json['created_at'] as String,
      );

  Map<String, dynamic> toJson() => {
        'id': id,
        'file_path': filePath,
        'filename': filename,
        'doc_type': docType,
        'created_at': createdAt,
      };
}

class IntelligenceAnswer {
  final String question;
  final String intent;
  final String answer;
  final int latencyMs;
  final int tokensUsed;

  const IntelligenceAnswer({
    required this.question,
    required this.intent,
    required this.answer,
    required this.latencyMs,
    required this.tokensUsed,
  });

  factory IntelligenceAnswer.fromJson(Map<String, dynamic> json) =>
      IntelligenceAnswer(
        question: (json['question'] as String?) ?? '',
        intent: (json['intent'] as String?) ?? 'search',
        answer: (json['answer'] as String?) ?? '',
        latencyMs: (json['latency_ms'] as int?) ?? 0,
        tokensUsed: (json['tokens_used'] as int?) ?? 0,
      );
}
