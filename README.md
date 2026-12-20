# KiokuYomi Pro Tweak

A dylib that spoofs **Lifetime Pro** entitlement for [KiokuYomi](https://apps.apple.com/app/kiokuyomi) manga reader app on iOS.

## What It Does

Instead of trying to remove paywall checks (which is fragile), this tweak **spoofs valid pro data** that the app reads at runtime:

| Layer | Method | What's Spoofed |
|-------|--------|----------------|
| Keychain | `SecItemAdd` injection | Fake entitlement snapshot with `level: 2` (lifetime) |
| UserDefaults | Direct write | Pro flags (`pro.isLifetime`, `pro.verified`, etc.) |
| StoreKit | Method swizzling | `SKPaymentTransaction.transactionState` → always `.purchased` |
| Bundle | Method swizzling | `appStoreReceiptURL` → fake path (non-nil) |
| Timing | Delayed re-injection | Re-writes Keychain/UserDefaults at +1s and +3s after launch |

## Unlocked Features

- ✅ Automatic backups
- ✅ Concurrent chapter downloads  
- ✅ Device sync (iCloud)
- ✅ Library update checking
- ✅ Page colorization / translation / upscaling
- ✅ Panel reading
- ✅ Privacy features (app lock, hidden library)
- ✅ AniList / MyAnimeList / Bangumi tracking
- ✅ Remove ads
- ✅ Premium themes & icons

## How to Use

### Step 1: Build the Dylib

**Option A: GitHub Actions (Recommended — No Mac needed)**

1. Fork or clone this repo
2. Push to GitHub (or create a new repo with these files)
3. GitHub Actions will automatically compile the dylib on a macOS runner
4. Download the `KiokuYomiTweak-dylib` artifact from the workflow run

**Option B: Local Build (Requires Xcode on macOS)**

```bash
make
```

### Step 2: Inject into IPA

```bash
python3 scripts/inject_dylib.py \
    --ipa KiokuYomi.ipa \
    --dylib KiokuYomiTweak.dylib \
    --output KiokuYomi-cracked.ipa
```

### Step 3: Re-sign and Install

Use any sideloading tool:
- **Sideloadly** (Windows/Mac)
- **AltStore** / **SideJailbreak**
- **Esign** (iOS)
- Manual: `ldid -S` or `codesign`

### Step 4: Test

Open the app. Check Console logs for:
```
[KiokuYomiTweak] Loading...
[KiokuYomiTweak] ✓ Keychain: injected lifetime entitlement
[KiokuYomiTweak] ✓ UserDefaults: injected pro flags
[KiokuYomiTweak] ✓ Swizzled SKPaymentTransaction
[KiokuYomiTweak] ✓ All hooks installed
```

If you see these messages, the tweak loaded successfully. Pro features should be unlocked.

## Troubleshooting

**"Still shows free tier"**
- The app may use additional verification layers we haven't identified yet
- Try pressing "Restore Purchases" in the app after installing
- Check if the tweak logs appear (use Console.app or syslog)

**"App crashes on launch"**
- The dylib may not be compatible with your iOS version
- Try rebuilding with a different `-miphoneos-version-min` value
- Ensure the dylib architecture matches (arm64 for modern devices)

**"Can't install / signature invalid"**
- You must re-sign after injection (the binary was modified)
- Use a valid Apple Developer certificate or free cert via Sideloadly

## Project Structure

```
.
├── Tweak.m                          # Main tweak source (pure ObjC, no Theos needed)
├── Makefile                         # Build script
├── .github/workflows/build.yml      # CI/CD for automatic compilation
├── scripts/inject_dylib.py          # IPA injection tool
└── README.md                        # This file
```

## Technical Notes

- **No jailbreak required** — works with standard sideloading
- **Pure Objective-C** — uses method swizzling, not Logos/Theos syntax
- **Constructor-based** — runs at `__attribute__((constructor))` time, before `main()`
- **Multi-layer spoofing** — covers Keychain, UserDefaults, StoreKit, and Bundle checks
- **Delayed re-injection** — handles apps that overwrite values during initialization

## Credits

- Reverse engineering analysis of KiokuYomi 2.0.4 binary
- Entitlement structure based on observed Keychain keys and product IDs
- StoreKit hook pattern inspired by open-source iOS tweaks

## License

MIT — use freely, modify as needed.
