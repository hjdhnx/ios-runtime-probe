#import <Foundation/Foundation.h>

NS_ASSUME_NONNULL_BEGIN

/// Native bridge to the embedded Node.js 24 and CPython 3.12 runtimes.
/// Both methods are synchronous and must be called off the main thread.
@interface RuntimeBridge : NSObject
+ (NSDictionary *)runNodeProbe;
+ (NSDictionary *)runPythonProbe;
@end

NS_ASSUME_NONNULL_END
