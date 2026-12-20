import 'package:flutter/material.dart';

import 'runtime/runtime_channel.dart';

void main() {
  runApp(const ProbeApp());
}

class ProbeApp extends StatelessWidget {
  const ProbeApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'iOS Runtime Probe',
      theme: ThemeData(colorSchemeSeed: Colors.teal),
      home: const ProbePage(),
    );
  }
}

class _LogLine {
  _LogLine(this.time, this.tag, this.text);
  final DateTime time;
  final String tag;
  final String text;
}

class ProbePage extends StatefulWidget {
  const ProbePage({super.key});

  @override
  State<ProbePage> createState() => _ProbePageState();
}

class _ProbePageState extends State<ProbePage> {
  final RuntimeChannel _channel = RuntimeChannel();
  final List<_LogLine> _lines = <_LogLine>[];
  final ScrollController _scroll = ScrollController();
  final Set<String> _running = <String>{};

  @override
  void dispose() {
    _scroll.dispose();
    super.dispose();
  }

  String _stamp(DateTime t) {
    String two(int v) => v.toString().padLeft(2, '0');
    return '${two(t.hour)}:${two(t.minute)}:${two(t.second)}';
  }

  void _append(String tag, String text) {
    if (!mounted) return;
    setState(() {
      for (final line in text.split('\n')) {
        _lines.add(_LogLine(DateTime.now(), tag, line));
      }
    });
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scroll.hasClients) {
        _scroll.jumpTo(_scroll.position.maxScrollExtent);
      }
    });
  }

  Future<void> _run(String tag, Future<ProbeResult> Function() probe) async {
    if (_running.contains(tag)) return;
    setState(() => _running.add(tag));
    _append(tag, '>>> starting $tag probe ...');
    try {
      final ProbeResult res = await probe();
      _append(tag, res.output);
      _append(
          tag, res.ok ? '=== $tag probe PASSED ===' : '=== $tag probe FAILED ===');
    } catch (e) {
      _append(tag, 'ERROR: $e');
    } finally {
      if (mounted) {
        setState(() => _running.remove(tag));
      }
    }
  }

  Widget _runButton(String key, String tag, String label) {
    final bool busy = _running.contains(tag);
    return Expanded(
      child: FilledButton.icon(
        key: Key(key),
        onPressed: busy ? null : () => _run(tag, () => _probeFor(tag)),
        icon: busy
            ? const SizedBox(
                width: 16,
                height: 16,
                child: CircularProgressIndicator(strokeWidth: 2),
              )
            : const Icon(Icons.play_arrow),
        label: Text(label),
      ),
    );
  }

  Future<ProbeResult> _probeFor(String tag) {
    switch (tag) {
      case 'python':
        return _channel.runPython();
      case 'node':
        return _channel.runNode();
      case 'php':
        return _channel.runPhp();
      default:
        throw StateError('unknown probe: $tag');
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('iOS Runtime Probe'),
        actions: <Widget>[
          IconButton(
            tooltip: '清空日志',
            icon: const Icon(Icons.delete_sweep_outlined),
            onPressed: () => setState(_lines.clear),
          ),
        ],
      ),
      body: Column(
        children: <Widget>[
          Padding(
            padding: const EdgeInsets.fromLTRB(12, 12, 12, 4),
            child: Row(
              children: <Widget>[
                _runButton('run_python', 'python', '运行 Python'),
                const SizedBox(width: 8),
                _runButton('run_node', 'node', '运行 Node.js'),
                const SizedBox(width: 8),
                _runButton('run_php', 'php', '运行 PHP'),
              ],
            ),
          ),
          const Padding(
            padding: EdgeInsets.symmetric(horizontal: 12),
            child: Align(
              alignment: Alignment.centerLeft,
              child: Text(
                'Node.js 24 / CPython 3.12 / PHP 8.3 (iOS embedded) — 运行结果输出到下方日志区',
                style: TextStyle(fontSize: 12, color: Colors.grey),
              ),
            ),
          ),
          const SizedBox(height: 8),
          Expanded(
            child: Container(
              width: double.infinity,
              margin: const EdgeInsets.fromLTRB(12, 0, 12, 12),
              padding: const EdgeInsets.all(10),
              decoration: BoxDecoration(
                color: const Color(0xFF101418),
                borderRadius: BorderRadius.circular(10),
              ),
              child: SelectionArea(
                child: _lines.isEmpty
                    ? const Center(
                        child: Text(
                          '点击上方按钮运行探针',
                          style: TextStyle(color: Colors.white54, fontSize: 13),
                        ),
                      )
                    : ListView.builder(
                        controller: _scroll,
                        itemCount: _lines.length,
                        itemBuilder: (BuildContext context, int i) {
                          final _LogLine l = _lines[i];
                          final Color color = l.tag == 'python'
                              ? const Color(0xFF8AD6FF)
                              : l.tag == 'php'
                                  ? const Color(0xFFFFD479)
                                  : const Color(0xFFB6F09C);
                          return Padding(
                            padding: const EdgeInsets.symmetric(vertical: 1),
                            child: Text.rich(
                              TextSpan(
                                style: const TextStyle(
                                  fontFamily: 'Menlo',
                                  fontSize: 11.5,
                                  height: 1.35,
                                  color: Color(0xFFE4E9EE),
                                ),
                                children: <InlineSpan>[
                                  TextSpan(
                                    text: '${_stamp(l.time)} [${l.tag}] ',
                                    style: TextStyle(color: color),
                                  ),
                                  TextSpan(text: l.text),
                                ],
                              ),
                            ),
                          );
                        },
                      ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}
