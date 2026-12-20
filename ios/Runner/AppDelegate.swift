import Flutter
import UIKit

@main
@objc class AppDelegate: FlutterAppDelegate, FlutterImplicitEngineDelegate {
  private var runtimeChannel: FlutterMethodChannel?

  override func application(
    _ application: UIApplication,
    didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?
  ) -> Bool {
    return super.application(application, didFinishLaunchingWithOptions: launchOptions)
  }

  func didInitializeImplicitFlutterEngine(_ engineBridge: FlutterImplicitEngineBridge) {
    GeneratedPluginRegistrant.register(with: engineBridge.pluginRegistry)

    let registrar = engineBridge.pluginRegistry.registrar(forPlugin: "RuntimeBridgeChannel")
    guard let messenger = registrar?.messenger() else { return }

    let channel = FlutterMethodChannel(
      name: "ios_runtime_probe/runtime",
      binaryMessenger: messenger
    )
    channel.setMethodCallHandler { call, result in
      switch call.method {
      case "runPython":
        // RuntimeBridge runs the script on a background queue; hop back to
        // the main thread only when invoking the Flutter result callback.
        DispatchQueue.global(qos: .userInitiated).async {
          let res = RuntimeBridge.runPythonProbe()
          DispatchQueue.main.async { result(res) }
        }
      case "runNode":
        DispatchQueue.global(qos: .userInitiated).async {
          let res = RuntimeBridge.runNodeProbe()
          DispatchQueue.main.async { result(res) }
        }
      case "runPhp":
        DispatchQueue.global(qos: .userInitiated).async {
          let res = RuntimeBridge.runPhpProbe()
          DispatchQueue.main.async { result(res) }
        }
      default:
        result(FlutterMethodNotImplemented)
      }
    }
    runtimeChannel = channel
  }
}
