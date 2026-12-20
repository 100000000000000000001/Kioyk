// KiokuYomiTweak.m
// Pure Objective-C dylib that spoofs Pro/Lifetime entitlement for KiokuYomi.
// Uses method swizzling + Keychain injection + StoreKit hooks.
// No Theos/Logos required — compiles with plain clang.

#import <Foundation/Foundation.h>
#import <Security/Security.h>
#import <StoreKit/StoreKit.h>
#import <objc/runtime.h>
#import <dlfcn.h>

#pragma mark - Configuration

static NSString *const kEntitlementSnapshotKey = @"kiokuyomi.pro.entitlement.snapshot";
static const NSInteger kProLifetimeLevel = 2;

#pragma mark - Fake Entitlement Data

static NSData *fakeEntitlementJSON(void) {
    // Build a JSON blob matching the app's expected entitlement snapshot format.
    // Based on RE: level=2 means .lifetime, productId matches App Store product.
    double now = [[NSDate date] timeIntervalSince1970];
    NSDictionary *snapshot = @{
        @"level": @(kProLifetimeLevel),
        @"productId": @"com.kaiba.kiokuyomi.pro.lifetime",
        @"verified": @YES,
        @"purchaseDate": @(now),
        @"originalPurchaseDate": @(now),
        @"expiresDate": [NSNull null],
        @"autoRenewable": @NO,
        @"inAppOwnershipType": @"PURCHASED",
        @"entitlementLevel": @(kProLifetimeLevel),
        @"isPro": @YES,
        @"hasLifetimeAccess": @YES,
    };
    return [NSJSONSerialization dataWithJSONObject:snapshot options:0 error:nil];
}

#pragma mark - Keychain Injection

static void injectFakeKeychainEntitlement(void) {
    NSString *bundleID = [[NSBundle mainBundle] bundleIdentifier];

    // Delete any existing entry for our key
    NSMutableDictionary *deleteQuery = [@{
        (id)kSecClass: (id)kSecClassGenericPassword,
        (id)kSecAttrAccount: kEntitlementSnapshotKey,
        (id)kSecAttrService: bundleID ?: @"KiokuYomi",
    } mutableCopy];
    SecItemDelete((__bridge CFDictionaryRef)deleteQuery);

    // Add fake pro entitlement
    NSMutableDictionary *addAttrs = [deleteQuery mutableCopy];
    NSData *payload = fakeEntitlementJSON();
    if (payload) {
        [addAttrs setObject:payload forKey:(id)kSecValueData];
        OSStatus status = SecItemAdd((__bridge CFDictionaryRef)addAttrs, NULL);
        if (status == errSecSuccess) {
            NSLog(@"[KiokuYomiTweak] ✓ Keychain: injected lifetime entitlement");
        } else {
            NSLog(@"[KiokuYomiTweak] ✗ Keychain: add failed (%d)", (int)status);
        }
    }
}

#pragma mark - UserDefaults Injection

static void injectFakeUserDefaults(void) {
    NSUserDefaults *defaults = [NSUserDefaults standardUserDefaults];
    [defaults setInteger:kProLifetimeLevel forKey:@"pro.entitlement.level"];
    [defaults setBool:YES forKey:@"pro.isLifetime"];
    [defaults setBool:YES forKey:@"pro.verified"];
    [defaults setBool:YES forKey:@"pro.features.unlocked"];
    [defaults setObject:@"com.kaiba.kiokuyomi.pro.lifetime" forKey:@"pro.activeProductId"];
    [defaults setBool:YES forKey:@"kiokuyomi.pro.enabled"];
    [defaults setBool:YES forKey:@"kiokuyomi.premium.active"];
    [defaults synchronize];
    NSLog(@"[KiokuYomiTweak] ✓ UserDefaults: injected pro flags");
}

#pragma mark - Method Swizzling Helpers

static void swizzleMethod(Class cls, SEL originalSel, SEL newSel) {
    Method original = class_getInstanceMethod(cls, originalSel);
    Method replacement = class_getInstanceMethod(cls, newSel);
    if (!original || !replacement) {
        NSLog(@"[KiokuYomiTweak] ✗ Could not find methods: %@ %s / %s", cls, sel_getName(originalSel), sel_getName(newSel));
        return;
    }
    method_exchangeImplementations(original, replacement);
}

static void addSwizzledMethod(Class cls, SEL newSel, IMP imp) {
    BOOL added = class_addMethod(cls, newSel, imp, method_getTypeEncoding(class_getInstanceMethod(cls, newSel)));
    if (!added) {
        NSLog(@"[KiokuYomiTweak] ✗ Failed to add method %s to %@", sel_getName(newSel), cls);
    }
}

#pragma mark - SKPaymentTransaction Hooks

@implementation SKPaymentTransaction (KiokuYomiTweak)

- (SKPaymentTransactionState)kt_transactionState {
    return SKPaymentTransactionStatePurchased;
}

- (BOOL)kt_failed {
    return NO;
}

@end

#pragma mark - NSBundle Hook (Receipt URL)

@implementation NSBundle (KiokuYomiTweak)

- (NSURL *)kt_appStoreReceiptURL {
    NSURL *original = [self kt_appStoreReceiptURL]; // calls original after swizzle
    if (!original) {
        NSString *fakePath = [NSString stringWithFormat:
            @"/private/var/mobile/Containers/Bundle/AppData/%@/storekit/receipt",
            [self bundleIdentifier] ?: @"unknown"];
        return [NSURL fileURLWithPath:fakePath];
    }
    return original;
}

@end

#pragma mark - StoreKit Transaction Observer Hook

// Hook the transaction updater/listener to always report purchases
@interface KTTransactionObserver : NSObject <SKPaymentTransactionObserver>
@end

@implementation KTTransactionObserver

- (void)paymentQueue:(SKPaymentQueue *)queue updatedTransactions:(NSArray<SKPaymentTransaction *> *)transactions {
    for (SKPaymentTransaction *transaction in transactions) {
        if (transaction.transactionState == SKPaymentTransactionStatePurchasing ||
            transaction.transactionState == SKPaymentTransactionStateFailed) {
            // Force-finish these transactions
            [[SKPaymentQueue defaultQueue] finishTransaction:transaction];
        }
    }
}

- (void)paymentQueue:(SKPaymentQueue *)queue restoredTransactions {
    // App called restore — we just let it proceed normally
}

@end

static KTTransactionObserver *g_transactionObserver = nil;

#pragma mark - Constructor (runs at dylib load time)

__attribute__((constructor))
static void kiokuyomi_tweak_init(void) {
    NSLog(@"[KiokuYomiTweak] Loading...");

    // 1. Inject fake entitlement into Keychain immediately
    injectFakeKeychainEntitlement();

    // 2. Inject fake flags into UserDefaults
    injectFakeUserDefaults();

    // 3. Swizzle SKPaymentTransaction methods
    Class txClass = [SKPaymentTransaction class];
    swizzleMethod(txClass, @selector(transactionState), @selector(kt_transactionState));
    swizzleMethod(txClass, @selector(failed), @selector(kt_failed));
    NSLog(@"[KiokuYomiTweak] ✓ Swizzled SKPaymentTransaction");

    // 4. Swizzle NSBundle.appStoreReceiptURL
    Class bundleClass = [NSBundle class];
    swizzleMethod(bundleClass, @selector(appStoreReceiptURL), @selector(kt_appStoreReceiptURL));
    NSLog(@"[KiokuYomiTweak] ✓ Swizzled NSBundle.appStoreReceiptURL");

    // 5. Register as StoreKit transaction observer
    g_transactionObserver = [[KTTransactionObserver alloc] init];
    [[SKPaymentQueue defaultQueue] addTransactionObserver:g_transactionObserver];
    NSLog(@"[KiokuYomiTweak] ✓ Registered StoreKit transaction observer");

    // 6. Schedule re-injection after delays (app may overwrite our values during launch)
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(1.0 * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
        injectFakeKeychainEntitlement();
        injectFakeUserDefaults();
        NSLog(@"[KiokuYomiTweak] ✓ Re-injected after 1s delay");
    });

    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(3.0 * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
        injectFakeKeychainEntitlement();
        injectFakeUserDefaults();
        NSLog(@"[KiokuYomiTweak] ✓ Re-injected after 3s delay");
    });

    NSLog(@"[KiokuYomiTweak] ✓ All hooks installed");
}
