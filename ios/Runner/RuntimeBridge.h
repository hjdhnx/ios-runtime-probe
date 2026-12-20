#import <Foundation/Foundation.h>

NS_ASSUME_NONNULL_BEGIN

/// Native bridge to the embedded Node.js 24, CPython 3.12 and PHP 8.3 runtimes.
/// All methods are synchronous and must be called off the main thread.
@interface RuntimeBridge : NSObject
+ (NSDictionary *)runNodeProbe;
+ (NSDictionary *)runPythonProbe;
+ (NSDictionary *)runPhpProbe;
@end

NS_ASSUME_NONNULL_END
