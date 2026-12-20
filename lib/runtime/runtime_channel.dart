import 'dart:async';

import 'package:flutter/services.dart';

class ProbeResult {
  const ProbeResult({required this.ok, required this.output});

  final bool ok;
  final String output;
}

/// Native bridge to the embedded Node.js 24 / CPython 3.12 / PHP 8.3 runtimes.
///
/// Native side lives in `ios/Runner/AppDelegate.swift`; method channel name
/// is shared with it.
class RuntimeChannel {
  static const MethodChannel _channel =
      MethodChannel('ios_runtime_probe/runtime');

  Future<ProbeResult> runPython() => _run('runPython');

  Future<ProbeResult> runNode() => _run('runNode');

  Future<ProbeResult> runPhp() => _run('runPhp');

  Future<ProbeResult> _run(String method) async {
    final Map<dynamic, dynamic>? map =
        await _channel.invokeMapMethod<dynamic, dynamic>(method);
    if (map == null) {
      return const ProbeResult(ok: false, output: 'native returned null');
    }
    return ProbeResult(
      ok: map['ok'] == true,
      output: (map['output'] ?? '').toString(),
    );
  }
}
