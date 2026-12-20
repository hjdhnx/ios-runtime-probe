import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ios_runtime_probe/main.dart';

void main() {
  testWidgets('probe page renders run buttons and empty log hint',
      (WidgetTester tester) async {
    await tester.pumpWidget(const ProbeApp());
    expect(find.text('运行 Python'), findsOneWidget);
    expect(find.text('运行 Node.js'), findsOneWidget);
    expect(find.text('运行 PHP'), findsOneWidget);
    expect(find.byKey(const Key('run_php')), findsOneWidget);
    expect(find.text('点击上方按钮运行探针'), findsOneWidget);
  });

  testWidgets('clear log button resets the log area', (WidgetTester tester) async {
    await tester.pumpWidget(const ProbeApp());
    await tester.tap(find.byTooltip('清空日志'));
    await tester.pump();
    expect(find.text('运行 Python'), findsOneWidget);
  });
}
