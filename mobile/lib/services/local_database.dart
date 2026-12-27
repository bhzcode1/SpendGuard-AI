import 'dart:convert';

import 'package:path/path.dart' as p;
import 'package:sqflite/sqflite.dart';

import '../models/models.dart';

/// Structured SQLite offline vault for receipts, products, upload queue, and mutation queue.
class LocalDatabase {
  Database? _db;
  final DatabaseFactory? _factory;
  final String? _customPath;

  LocalDatabase({DatabaseFactory? factory, String? customPath})
      : _factory = factory,
        _customPath = customPath;

  Future<Database> get database async {
    if (_db != null && _db!.isOpen) return _db!;
    final dbFactory = _factory ?? databaseFactory;
    final dbPath = _customPath ?? p.join(await dbFactory.getDatabasesPath(), 'spendguard_offline.db');
    _db = await dbFactory.openDatabase(
      dbPath,
      options: OpenDatabaseOptions(
        version: 1,
        onCreate: (db, version) async {
          await db.execute('''
            CREATE TABLE receipts (
              id TEXT PRIMARY KEY,
              merchant_name TEXT,
              invoice_number TEXT,
              category TEXT,
              purchase_date TEXT,
              total_amount REAL,
              payload_json TEXT NOT NULL,
              updated_at TEXT NOT NULL
            )
          ''');
          await db.execute('CREATE INDEX ix_local_receipts_date ON receipts(purchase_date)');
          await db.execute('''
            CREATE TABLE products (
              id TEXT PRIMARY KEY,
              name TEXT,
              category TEXT,
              warranty_expiry TEXT,
              payload_json TEXT NOT NULL,
              updated_at TEXT NOT NULL
            )
          ''');
          await db.execute('''
            CREATE TABLE upload_queue (
              id TEXT PRIMARY KEY,
              file_path TEXT NOT NULL,
              filename TEXT NOT NULL,
              doc_type TEXT NOT NULL,
              attempts INTEGER NOT NULL DEFAULT 0,
              created_at TEXT NOT NULL
            )
          ''');
          await db.execute('''
            CREATE TABLE mutation_queue (
              client_mutation_id TEXT PRIMARY KEY,
              entity_type TEXT NOT NULL,
              entity_id TEXT NOT NULL,
              operation TEXT NOT NULL,
              base_version INTEGER,
              payload_json TEXT NOT NULL,
              created_at TEXT NOT NULL
            )
          ''');
        },
      ),
    );
    return _db!;
  }

  Future<void> upsertReceipts(List<ReceiptRecord> items) async {
    final db = await database;
    final now = DateTime.now().toUtc().toIso8601String();
    await db.transaction((txn) async {
      final batch = txn.batch();
      for (final r in items) {
        batch.insert(
          'receipts',
          {
            'id': r.id,
            'merchant_name': r.merchantName,
            'invoice_number': r.invoiceNumber,
            'category': r.category,
            'purchase_date': r.purchaseDate,
            'total_amount': r.totalAmount,
            'payload_json': jsonEncode(r.toJson()),
            'updated_at': now,
          },
          conflictAlgorithm: ConflictAlgorithm.replace,
        );
      }
      await batch.commit(noResult: true);
    });
  }

  Future<List<ReceiptRecord>> getReceipts({String? query}) async {
    final db = await database;
    List<Map<String, Object?>> rows;
    if (query != null && query.trim().isNotEmpty) {
      final like = '%${query.trim()}%';
      rows = await db.query(
        'receipts',
        where: 'merchant_name LIKE ? OR invoice_number LIKE ? OR category LIKE ? OR payload_json LIKE ?',
        whereArgs: [like, like, like, like],
        orderBy: 'purchase_date DESC',
      );
    } else {
      rows = await db.query('receipts', orderBy: 'purchase_date DESC');
    }
    return rows
        .map((r) => ReceiptRecord.fromJson(jsonDecode(r['payload_json'] as String) as Map<String, dynamic>))
        .toList();
  }

  Future<void> upsertProducts(List<ProductRecord> items) async {
    final db = await database;
    final now = DateTime.now().toUtc().toIso8601String();
    await db.transaction((txn) async {
      final batch = txn.batch();
      for (final prod in items) {
        batch.insert(
          'products',
          {
            'id': prod.id,
            'name': prod.name,
            'category': prod.category,
            'warranty_expiry': prod.warrantyExpiry,
            'payload_json': jsonEncode(prod.toJson()),
            'updated_at': now,
          },
          conflictAlgorithm: ConflictAlgorithm.replace,
        );
      }
      await batch.commit(noResult: true);
    });
  }

  Future<List<ProductRecord>> getProducts() async {
    final db = await database;
    final rows = await db.query('products', orderBy: 'name ASC');
    return rows
        .map((r) => ProductRecord.fromJson(jsonDecode(r['payload_json'] as String) as Map<String, dynamic>))
        .toList();
  }

  Future<void> enqueueUpload(QueuedUpload item) async {
    final db = await database;
    await db.insert(
      'upload_queue',
      {
        'id': item.id,
        'file_path': item.filePath,
        'filename': item.filename,
        'doc_type': item.docType,
        'attempts': 0,
        'created_at': item.createdAt,
      },
      conflictAlgorithm: ConflictAlgorithm.ignore,
    );
  }

  Future<List<QueuedUpload>> getUploadQueue() async {
    final db = await database;
    final rows = await db.query('upload_queue', orderBy: 'created_at ASC');
    return rows
        .map((r) => QueuedUpload(
              id: r['id'] as String,
              filePath: r['file_path'] as String,
              filename: r['filename'] as String,
              docType: r['doc_type'] as String,
              createdAt: r['created_at'] as String,
            ))
        .toList();
  }

  Future<void> removeQueuedUpload(String id) async {
    final db = await database;
    await db.delete('upload_queue', where: 'id = ?', whereArgs: [id]);
  }

  Future<void> enqueueMutation(Map<String, dynamic> mutation) async {
    final db = await database;
    await db.insert(
      'mutation_queue',
      {
        'client_mutation_id': mutation['client_mutation_id'] as String,
        'entity_type': mutation['entity_type'] as String,
        'entity_id': mutation['entity_id'] as String,
        'operation': mutation['operation'] as String,
        'base_version': mutation['base_version'] as int?,
        'payload_json': jsonEncode(mutation['payload'] ?? {}),
        'created_at': DateTime.now().toUtc().toIso8601String(),
      },
      conflictAlgorithm: ConflictAlgorithm.replace,
    );
  }

  Future<List<Map<String, dynamic>>> getMutationQueue() async {
    final db = await database;
    final rows = await db.query('mutation_queue', orderBy: 'created_at ASC');
    return rows
        .map((r) => {
              'client_mutation_id': r['client_mutation_id'],
              'entity_type': r['entity_type'],
              'entity_id': r['entity_id'],
              'operation': r['operation'],
              'base_version': r['base_version'],
              'payload': jsonDecode(r['payload_json'] as String),
            })
        .toList();
  }

  Future<void> removeQueuedMutation(String id) async {
    final db = await database;
    await db.delete('mutation_queue', where: 'client_mutation_id = ?', whereArgs: [id]);
  }

  Future<void> clearAll() async {
    final db = await database;
    await db.transaction((txn) async {
      await txn.delete('receipts');
      await txn.delete('products');
      await txn.delete('upload_queue');
      await txn.delete('mutation_queue');
    });
  }

  Future<void> close() async {
    if (_db != null && _db!.isOpen) {
      await _db!.close();
    }
    _db = null;
  }
}
