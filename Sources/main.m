#import <Cocoa/Cocoa.h>
#import <WebKit/WebKit.h>
#if ASTER_ACCOUNTS
#import <UserNotifications/UserNotifications.h>
#import "AsterNative-Swift.h"
static NSString *const appTitle = @"Aster";
#else
static NSString *const appTitle = @"AI Usage Hub";
#endif

static const CGFloat dashboardWidth = 428.0;
static const CGFloat initialDashboardHeight = 480.0;
static const CGFloat compactStatusWidth = 20.0;

// Keeps the value about four digits wide so the status item does not jump around.
static NSString *AUHFormatUSD(double v) {
    if (v >= 1000.0) return [NSString stringWithFormat:@"%.1fk", v / 1000.0];
    if (v >= 100.0) return [NSString stringWithFormat:@"%.0f", v];
    if (v >= 10.0) return [NSString stringWithFormat:@"%.1f", v];
    return [NSString stringWithFormat:@"%.2f", v];
}

// Value in medium-weight tabular digits; "$", labels and separators small and secondary.
static NSAttributedString *AUHMenuBarTitle(NSArray<NSDictionary *> *parts) {
    NSFont *valueFont = [NSFont monospacedDigitSystemFontOfSize:12.0 weight:NSFontWeightMedium];
    NSFont *minorFont = [NSFont systemFontOfSize:10.0 weight:NSFontWeightRegular];
    NSDictionary *valueAttrs = @{NSFontAttributeName: valueFont,
                                 NSForegroundColorAttributeName: NSColor.labelColor};
    NSDictionary *minorAttrs = @{NSFontAttributeName: minorFont,
                                 NSForegroundColorAttributeName: NSColor.secondaryLabelColor,
                                 NSBaselineOffsetAttributeName: @0.5};
    NSMutableAttributedString *title = [[NSMutableAttributedString alloc] init];
    void (^add)(NSString *, NSDictionary *) = ^(NSString *text, NSDictionary *attrs) {
        [title appendAttributedString:[[NSAttributedString alloc] initWithString:text attributes:attrs]];
    };
    [parts enumerateObjectsUsingBlock:^(NSDictionary *part, NSUInteger idx, BOOL *stop) {
        if (idx > 0) add(@"  ·  ", minorAttrs);
        NSString *label = part[@"label"];
        if (label.length > 0) add([label stringByAppendingString:@" "], minorAttrs);
        if (![part[@"percentage"] boolValue]) add(@"$", minorAttrs);
        add(part[@"value"], valueAttrs);
    }];
    return title;
}

// Accessory apps have no main menu to forward Close and Edit shortcuts.
@interface AUHExplorerWindow : NSWindow
@end

@implementation AUHExplorerWindow
- (BOOL)performKeyEquivalent:(NSEvent *)event {
    NSEventModifierFlags modifiers = event.modifierFlags & (NSEventModifierFlagCommand |
        NSEventModifierFlagControl | NSEventModifierFlagOption | NSEventModifierFlagShift);
    if (modifiers == NSEventModifierFlagCommand) {
        NSString *key = event.charactersIgnoringModifiers.lowercaseString;
        if ([key isEqualToString:@"w"]) {
            [self performClose:nil];
            return YES;
        }
        SEL edit = NULL;
        if ([key isEqualToString:@"a"]) edit = @selector(selectAll:);
        else if ([key isEqualToString:@"c"]) edit = @selector(copy:);
        else if ([key isEqualToString:@"x"]) edit = @selector(cut:);
        else if ([key isEqualToString:@"v"]) edit = @selector(paste:);
        if (edit && [self.firstResponder respondsToSelector:edit] &&
            [NSApp sendAction:edit to:self.firstResponder from:self]) return YES;
    }
    return [super performKeyEquivalent:event];
}
@end

@interface AppDelegate : NSObject <NSApplicationDelegate, NSWindowDelegate, WKScriptMessageHandler, WKNavigationDelegate>
@property (strong, nonatomic) NSStatusItem *statusItem;
@property (strong, nonatomic) NSPopover *popover;
@property (strong, nonatomic) NSWindow *fallbackWindow;
@property (strong, nonatomic) WKWebView *webView;
@property (strong, nonatomic) NSWindow *explorerWindow;
@property (strong, nonatomic) WKWebView *explorerWebView;
@property (copy, nonatomic) NSDictionary *pendingSelection;
@property (copy, nonatomic) NSDictionary *preferences;
@property (assign, nonatomic) BOOL explorerLoaded;
@property (assign, nonatomic) NSUInteger presentationGeneration;
@property (strong, nonatomic) NSTimer *timer;
@property (copy, nonatomic) NSString *resDir;
@property (copy, nonatomic) NSString *dataDir;
@property (copy, nonatomic) NSString *barStyle;
@property (copy, nonatomic) NSString *barScope;
@property (copy, nonatomic) NSString *uiLang;
@property (assign, nonatomic) BOOL showInDock;
@property (assign, nonatomic) BOOL statusOccluded;
@property (assign, nonatomic) BOOL compactStatusItem;
@property (assign, nonatomic) CGFloat dashboardHeight;
@property (copy, nonatomic) NSDictionary *latestPayload;
@property (copy, nonatomic) NSString *dashboardJSON;
@property (copy, nonatomic) NSString *explorerJSON;
@property (assign, nonatomic) BOOL pageLoaded;
@property (assign, nonatomic) BOOL xaiImportInProgress;
@property (assign, nonatomic) BOOL engineInFlight;
@property (assign, nonatomic) BOOL engineIncludesExplorer;
@property (assign, nonatomic) BOOL pendingRefresh;
@property (assign, nonatomic) BOOL pendingForceSync;
#if ASTER_ACCOUNTS
@property (strong, nonatomic) AsterAccounts *accounts;
@property (copy, nonatomic) NSDictionary *accountSnapshot;
@property (copy, nonatomic) NSString *activeProfile;
@property (assign, nonatomic) BOOL accountPushScheduled;
@property (assign, nonatomic) BOOL compactAccountPicker;
@property (assign, nonatomic) BOOL explorerAccountPicker;
@property (strong, nonatomic) dispatch_queue_t updateQueue;
@property (copy, nonatomic) NSDictionary *updateInfo;
@property (assign, nonatomic) NSTimeInterval nextUpdatePoll;
#endif
@end

@implementation AppDelegate

- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    NSString *bundleRes = [[NSBundle mainBundle] resourcePath];
    self.resDir = bundleRes ?: [[NSFileManager defaultManager] currentDirectoryPath];
    self.dataDir = [NSHomeDirectory() stringByAppendingPathComponent:@"Library/Application Support/AIUsageHub"];
    [[NSFileManager defaultManager] createDirectoryAtPath:self.dataDir
                              withIntermediateDirectories:YES
                                               attributes:@{NSFilePosixPermissions: @(0700)}
                                                    error:nil];

    NSString *pricingPath = [self.dataDir stringByAppendingPathComponent:@"pricing.json"];
    NSString *defaultPricing = [self.resDir stringByAppendingPathComponent:@"pricing.default.json"];
    if (![[NSFileManager defaultManager] fileExistsAtPath:pricingPath] &&
        [[NSFileManager defaultManager] fileExistsAtPath:defaultPricing]) {
        [[NSFileManager defaultManager] copyItemAtPath:defaultPricing toPath:pricingPath error:nil];
    }

    NSString *savedStyle = [[NSUserDefaults standardUserDefaults] stringForKey:@"barStyleV2"];
    self.barStyle = savedStyle.length > 0 ? savedStyle : @"compact_month";
    NSString *savedScope = [[NSUserDefaults standardUserDefaults] stringForKey:@"barScopeV2"];
    self.barScope = savedScope.length > 0 ? savedScope : @"all";
    NSString *savedLang = [[NSUserDefaults standardUserDefaults] stringForKey:@"uiLangV2"];
    if (savedLang.length > 0) {
        self.uiLang = savedLang;
    } else {
        NSString *pref = [[NSLocale preferredLanguages] firstObject] ?: @"en";
        self.uiLang = [pref hasPrefix:@"zh"] ? @"zh" : @"en";
    }
    self.showInDock = [[NSUserDefaults standardUserDefaults] boolForKey:@"showInDock"];

    if (self.showInDock) {
        [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
    }

    NSString *statusName = @"AIUsageHub";
    NSUserDefaults *defaults = [NSUserDefaults standardUserDefaults];
    // Seed a position near the right edge. AppKit then saves any manual move.
    NSString *positionKey = [@"NSStatusItem Preferred Position " stringByAppendingString:statusName];
    if (![defaults objectForKey:positionKey]) {
        [defaults setInteger:0 forKey:positionKey];
    }
    self.statusItem = [[NSStatusBar systemStatusBar] statusItemWithLength:compactStatusWidth];
    self.statusItem.autosaveName = statusName;
    self.statusItem.visible = YES;
    NSStatusBarButton *statusButton = self.statusItem.button;
    statusButton.font = [NSFont monospacedDigitSystemFontOfSize:12.0 weight:NSFontWeightMedium];
    NSImage *bolt = [NSImage imageWithSystemSymbolName:@"chart.bar.fill" accessibilityDescription:appTitle];
    statusButton.image = [bolt imageWithSymbolConfiguration:
        [NSImageSymbolConfiguration configurationWithPointSize:12 weight:NSFontWeightMedium scale:NSImageSymbolScaleMedium]];
    statusButton.image.template = YES;
    statusButton.imagePosition = NSImageOnly;
    statusButton.toolTip = appTitle;
    statusButton.target = self;
    statusButton.action = @selector(toggleUI:);
    self.dashboardHeight = initialDashboardHeight;
    [[NSNotificationCenter defaultCenter] addObserver:self selector:@selector(screenParametersDidChange:)
        name:NSApplicationDidChangeScreenParametersNotification object:NSApp];

    self.preferences = [defaults dictionaryForKey:@"preferencesV1"] ?: @{};
    self.webView = [self makeWebViewWithFrame:NSMakeRect(0, 0, dashboardWidth, initialDashboardHeight) compact:YES];

    NSViewController *vc = [[NSViewController alloc] init];
    vc.view = [[NSView alloc] initWithFrame:self.webView.frame];
    [self attachDashboardToView:vc.view];

    self.popover = [[NSPopover alloc] init];
    self.popover.appearance = [NSAppearance appearanceNamed:NSAppearanceNameDarkAqua];
    self.popover.behavior = NSPopoverBehaviorTransient;
    self.popover.animates = YES;
    self.popover.contentViewController = vc;
    [self resizeDashboard];

    self.timer = [NSTimer scheduledTimerWithTimeInterval:25.0
                                                  target:self
                                                selector:@selector(timerTick)
                                                userInfo:nil
                                                 repeats:YES];

#if ASTER_ACCOUNTS
    self.accounts = [AsterAccounts new];
    [self updateAccountAppearance];
    __weak typeof(self) weakSelf = self;
    [self.accounts startWithChangeHandler:^(NSString *json) {
        [weakSelf acceptAccountSnapshot:json];
    }];
    self.updateQueue = dispatch_queue_create("io.github.aster.release-updates", DISPATCH_QUEUE_SERIAL);
    [self pollReleaseUpdates];
#endif
    NSArray *arguments = NSProcessInfo.processInfo.arguments;
    if ([arguments containsObject:@"--explore"]) {
        [self openExplorer:@{}];
    } else {
        [self refreshDataWithSync:NO];
    }
    if ([arguments containsObject:@"--present"] && ![arguments containsObject:@"--explore"]) {
        NSUInteger generation = self.presentationGeneration;
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(0.55 * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
            if (generation == self.presentationGeneration) [self presentDashboard];
        });
    }
}

#if ASTER_ACCOUNTS
- (NSApplicationTerminateReply)applicationShouldTerminate:(NSApplication *)sender {
    return self.accounts.isBusy ? NSTerminateCancel : NSTerminateNow;
}

- (void)applicationWillTerminate:(NSNotification *)notification {
    [self.timer invalidate];
    [self.accounts stop];
}

// Swift only supplies masked display data and local profile handles. Never
// forward credentials, file paths, or subscription responses into WebKit.
- (void)acceptAccountSnapshot:(NSString *)json {
    NSData *data = [json dataUsingEncoding:NSUTF8StringEncoding];
    NSDictionary *snapshot = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
    if (![snapshot isKindOfClass:NSDictionary.class] || ![snapshot[@"accounts"] isKindOfClass:NSArray.class]) return;
    self.accountSnapshot = snapshot;
    // Coalesce the per-profile events that arrive during a quota refresh.
    if (self.accountPushScheduled) return;
    self.accountPushScheduled = YES;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 90 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
        self.accountPushScheduled = NO;
        [self publishAccountsToView:self.webView];
        [self publishAccountsToView:self.explorerWebView];
        [self updateMenuBarTitle];
        NSString *active = @"";
        for (NSDictionary *item in self.accountSnapshot[@"accounts"]) {
            if ([item[@"active"] boolValue]) active = item[@"id"];
        }
        BOOL changed = self.activeProfile && ![active isEqualToString:self.activeProfile];
        self.activeProfile = active;
        if (changed) {
            if (self.engineInFlight) self.pendingRefresh = YES;
            else [self refreshDataWithSync:NO];
        }
    });
}

- (void)updateAccountAppearance {
    id glass = self.preferences[@"glass"];
    [self.accounts setPrivacyMode:(!self.latestPayload || [self.latestPayload[@"privacyMode"] boolValue])
                           glass:([glass isKindOfClass:NSNumber.class] ? glass : nil)];
}

- (void)publishAccountsToView:(WKWebView *)view {
    if (!view || !self.accountSnapshot || !(view == self.webView ? self.pageLoaded : self.explorerLoaded)) return;
    NSDictionary *snapshot = self.accountSnapshot;
    if (!self.latestPayload || [self.latestPayload[@"privacyMode"] boolValue]) {
        NSMutableArray *masked = [NSMutableArray array];
        for (NSDictionary *item in snapshot[@"accounts"]) {
            NSMutableDictionary *safe = [item mutableCopy];
            [safe removeObjectsForKeys:@[@"label", @"plan"]];
            [masked addObject:safe];
        }
        NSMutableDictionary *safe = [snapshot mutableCopy];
        safe[@"accounts"] = masked;
        snapshot = safe;
    }
    [view callAsyncJavaScript:@"window.updateAccounts(snapshot)" arguments:@{@"snapshot": snapshot}
                      inFrame:nil inContentWorld:WKContentWorld.pageWorld completionHandler:nil];
}

- (void)publishReleaseToView:(WKWebView *)view {
    if (!view || !self.updateInfo || !(view == self.webView ? self.pageLoaded : self.explorerLoaded)) return;
    [view callAsyncJavaScript:@"window.AsterUpdates?.update(info)" arguments:@{@"info": self.updateInfo}
                      inFrame:nil inContentWorld:WKContentWorld.pageWorld completionHandler:nil];
}

- (NSString *)availableReleaseVersion {
    NSString *version = self.updateInfo[@"version"];
    if (![self.updateInfo[@"available"] isEqual:@YES] || ![version isKindOfClass:NSString.class]) return nil;
    // Match the numeric stable-tag grammar used by release_updates.py.
    NSPredicate *valid = [NSPredicate predicateWithFormat:@"SELF MATCHES %@",
        @"(?:0|[1-9][0-9]{0,8})(?:[.](?:0|[1-9][0-9]{0,8})){2}"];
    return [valid evaluateWithObject:version] ? version : nil;
}

- (void)pollReleaseUpdates {
    NSTimeInterval now = NSDate.timeIntervalSinceReferenceDate;
    if (now < self.nextUpdatePoll || [self.updateInfo[@"enabled"] isEqual:@NO]) return;
    self.nextUpdatePoll = now + 3600;
    [self runReleaseAction:@"poll"];
}

- (void)runReleaseAction:(NSString *)action {
    // Serialize preference writes with release checks, independently of usage
    // scans, account refreshes and the main thread.
    NSString *script = [self.resDir stringByAppendingPathComponent:@"release_updates.py"];
    NSString *directory = self.dataDir;
    dispatch_async(self.updateQueue, ^{
        NSTask *task = [NSTask new];
        task.executableURL = [self engineInterpreterURL];
        task.arguments = @[@"-B", script, action];
        NSMutableDictionary *env = [NSProcessInfo.processInfo.environment mutableCopy];
        env[@"AI_USAGE_HUB_DATA_DIR"] = directory;
        if (!env[@"SSL_CERT_FILE"] && [[NSFileManager defaultManager] fileExistsAtPath:@"/etc/ssl/cert.pem"]) {
            env[@"SSL_CERT_FILE"] = @"/etc/ssl/cert.pem";
        }
        task.environment = env;
        NSPipe *pipe = [NSPipe pipe];
        task.standardOutput = pipe;
        task.standardError = NSFileHandle.fileHandleWithNullDevice;
        NSDictionary *result = nil;
        if ([task launchAndReturnError:nil]) {
            NSData *output = [pipe.fileHandleForReading readDataToEndOfFile];
            [task waitUntilExit];
            id info = output.length ? [NSJSONSerialization JSONObjectWithData:output options:0 error:nil] : nil;
            if ([info isKindOfClass:NSDictionary.class] && [info[@"enabled"] isKindOfClass:NSNumber.class]) {
                result = info;
            }
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            if (result) {
                self.updateInfo = result;
            } else {
                NSString *version = [NSBundle.mainBundle objectForInfoDictionaryKey:@"CFBundleShortVersionString"];
                NSMutableDictionary *fallback = [self.updateInfo mutableCopy] ?: [@{
                    @"current": version ?: @"", @"enabled": @YES, @"available": @NO, @"version": @"",
                    @"notes": @"", @"dismissed": @NO, @"checkedAt": @0
                } mutableCopy];
                fallback[@"error"] = @"unavailable";
                self.updateInfo = fallback;
            }
            [self publishReleaseToView:self.webView];
            [self publishReleaseToView:self.explorerWebView];
            [self updateMenuBarTitle];
        });
    });
}

// Only the two bundled documents and the compact preview may navigate.
// In particular, a document reached through a link must never inherit an
// account-management bridge.
- (void)webView:(WKWebView *)view decidePolicyForNavigationAction:(WKNavigationAction *)action
 decisionHandler:(void (^)(WKNavigationActionPolicy))decisionHandler {
    NSURL *url = action.request.URL;
    BOOL main = action.targetFrame.isMainFrame;
    BOOL explorer = view == self.explorerWebView;
    NSString *file = main && explorer ? @"explorer.html" : @"dashboard.html";
    BOOL allowed = url.isFileURL && [url.path isEqualToString:[self.resDir stringByAppendingPathComponent:file]] &&
        (main || (explorer && [url.fragment isEqualToString:@"preview"]));
    decisionHandler(allowed ? WKNavigationActionPolicyAllow : WKNavigationActionPolicyCancel);
}
#endif

#if ASTER_ACCOUNTS
- (void)pollAccountQuotasOnOpen:(BOOL)opened {
    BOOL compact = [self isDashboardVisible];
    BOOL explorer = self.explorerWindow.isVisible && !self.explorerWindow.isMiniaturized;
    BOOL picker = (compact && self.compactAccountPicker) || (explorer && self.explorerAccountPicker);
    [self.accounts pollQuotasVisible:compact || explorer picker:picker opened:opened];
}
#endif

- (void)timerTick {
#if ASTER_ACCOUNTS
    [self pollAccountQuotasOnOpen:NO];
    [self pollReleaseUpdates];
#endif
    [self refreshDataWithSync:NO];
}

- (BOOL)applicationShouldHandleReopen:(NSApplication *)sender hasVisibleWindows:(BOOL)flag {
    if (self.explorerWindow.isVisible || self.explorerWindow.isMiniaturized) {
        [self openExplorer:@{}];
    } else {
        [self presentDashboard];
    }
    return YES;
}

- (BOOL)isStatusItemVisibleOnBar {
    NSStatusBarButton *button = self.statusItem.button;
    NSWindow *anchor = button.window;
    if (!self.statusItem.isVisible || !anchor.isVisible) return NO;
    if (anchor.occlusionState & NSWindowOcclusionStateVisible) return YES;

    // The status window can lack the normal occlusion bit. Check the button
    // itself, since the surrounding window can extend beyond the menu bar.
    NSPoint center = NSMakePoint(NSMidX(button.bounds), NSMidY(button.bounds));
    center = [anchor convertPointToScreen:[button convertPoint:center toView:nil]];
    for (NSScreen *screen in NSScreen.screens) {
        if (screen.safeAreaInsets.top > 0) {
            if (NSPointInRect(center, screen.auxiliaryTopLeftArea)
                || NSPointInRect(center, screen.auxiliaryTopRightArea)) return YES;
        } else {
            NSRect frame = screen.frame;
            CGFloat barHeight = NSStatusBar.systemStatusBar.thickness;
            NSRect top = NSMakeRect(NSMinX(frame), NSMaxY(frame) - barHeight, NSWidth(frame), barHeight);
            if (NSPointInRect(center, top)) return YES;
        }
    }
    return NO;
}

- (void)screenParametersDidChange:(NSNotification *)notification {
    self.compactStatusItem = NO;
    [self updateMenuBarTitle];
    [self resizeDashboard];
    [self fitExplorerToScreen];
}

- (void)toggleUI:(id)sender {
    if (self.popover.isShown) {
        [self.popover performClose:sender];
        return;
    }
    // A click on the status button proves its anchor is currently available.
    [self refreshDataWithSync:NO];
    [self showDashboardPopover];
}

- (void)showDashboardPopover {
    self.statusOccluded = NO;
    [self.fallbackWindow orderOut:nil];
    if (!self.showInDock && NSApp.activationPolicy != NSApplicationActivationPolicyAccessory) {
        [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
    }
    [self attachDashboardToView:self.popover.contentViewController.view];
    [self resizeDashboard];
    [self pushToView:self.webView];
    NSStatusBarButton *button = self.statusItem.button;
    if (!self.popover.isShown && button.window) {
        [self.popover showRelativeToRect:button.bounds ofView:button preferredEdge:NSRectEdgeMinY];
    }
#if ASTER_ACCOUNTS
    [self pollAccountQuotasOnOpen:YES];
#endif
}

- (void)useCompactStatusItem {
    self.compactStatusItem = YES;
    self.statusItem.length = compactStatusWidth;
    self.statusItem.button.title = @"";
    self.statusItem.button.imagePosition = NSImageOnly;
}

- (void)presentDashboard {
    NSUInteger generation = ++self.presentationGeneration;
    [self refreshDataWithSync:NO];

    // Try the narrow icon before opening a separate window.
    if (![self isStatusItemVisibleOnBar]) {
        [self useCompactStatusItem];
    }

    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(0.20 * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
        if (generation != self.presentationGeneration) return;
        if ([self isStatusItemVisibleOnBar] && self.statusItem.button.window) {
            [self showDashboardPopover];
            if (!self.popover.isShown) {
                [self showFallbackDashboard];
            }
        } else {
            [self showFallbackDashboard];
        }
    });
}

- (void)showFallbackDashboard {
    self.statusOccluded = YES;
    // Keep the fallback accessible in the Dock for this session.
    if (NSApp.activationPolicy != NSApplicationActivationPolicyRegular) {
        [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
    }
    [self showFallbackWindow];
    [self pushToView:self.webView];
}

- (void)resizeDashboard {
    NSScreen *menuScreen = self.statusItem.button.window.screen ?: [NSScreen mainScreen];
    CGFloat popoverMaximum = menuScreen ? NSHeight(menuScreen.visibleFrame) - 24.0 : self.dashboardHeight;
    CGFloat popoverHeight = MIN(self.dashboardHeight, MAX(180.0, popoverMaximum));
    if (fabs(self.popover.contentSize.height - popoverHeight) >= 1.0) {
        self.popover.contentSize = NSMakeSize(dashboardWidth, popoverHeight);
    }

    NSWindow *window = self.fallbackWindow;
    if (!window) return;
    NSScreen *screen = window.screen ?: [NSScreen mainScreen];
    NSRect oldFrame = window.frame;
    NSRect content = [window contentRectForFrameRect:oldFrame];
    CGFloat chromeHeight = NSHeight(oldFrame) - NSHeight(content);
    CGFloat maximum = screen ? NSHeight(screen.visibleFrame) - chromeHeight - 20.0 : self.dashboardHeight;
    CGFloat height = MIN(self.dashboardHeight, MAX(180.0, maximum));
    if (fabs(NSHeight(content) - height) < 1.0) return;
    content.size.height = height;
    NSRect frame = [window frameRectForContentRect:content];
    CGFloat top = NSMaxY(oldFrame);
    if (screen) {
        NSRect visible = screen.visibleFrame;
        top = MIN(NSMaxY(visible) - 8.0, MAX(top, NSMinY(visible) + NSHeight(frame) + 8.0));
    }
    frame.origin.y = top - NSHeight(frame);
    [window setFrame:frame display:window.isVisible animate:NO];
}

- (void)attachDashboardToView:(NSView *)hostView {
    if (self.webView.superview != hostView) {
        [self.webView removeFromSuperview];
        [hostView addSubview:self.webView];
    }
    self.webView.frame = hostView.bounds;
    self.webView.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
}

// The popover has its own material. Supply one beneath the two standalone windows.
- (void)applyGlassToWindow:(NSWindow *)window {
    window.appearance = [NSAppearance appearanceNamed:NSAppearanceNameDarkAqua];
    window.opaque = NO;
    window.titlebarAppearsTransparent = YES;
    window.titlebarSeparatorStyle = NSTitlebarSeparatorStyleNone;
    window.backgroundColor = NSColor.clearColor;
    NSVisualEffectView *glass = [[NSVisualEffectView alloc] initWithFrame:window.contentView.bounds];
    glass.material = NSVisualEffectMaterialHUDWindow;
    glass.blendingMode = NSVisualEffectBlendingModeBehindWindow;
    glass.state = NSVisualEffectStateActive;
    glass.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    [window.contentView addSubview:glass positioned:NSWindowBelow relativeTo:nil];
}

- (void)showFallbackWindow {
    if (self.popover.isShown) {
        [self.popover performClose:nil];
    }
    if (!self.fallbackWindow) {
        NSRect frame = NSMakeRect(0, 0, dashboardWidth, initialDashboardHeight);
        NSWindowStyleMask style = NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskMiniaturizable;
        self.fallbackWindow = [[NSWindow alloc] initWithContentRect:frame
                                                          styleMask:style
                                                            backing:NSBackingStoreBuffered
                                                              defer:NO];
        [self applyGlassToWindow:self.fallbackWindow];
        self.fallbackWindow.releasedWhenClosed = NO;
        self.fallbackWindow.level = NSFloatingWindowLevel;

        NSScreen *screen = [NSScreen mainScreen];
        if (screen) {
            NSRect vf = screen.visibleFrame;
            NSPoint topRight = NSMakePoint(NSMaxX(vf) - NSWidth(self.fallbackWindow.frame) - 18.0,
                NSMaxY(vf) - NSHeight(self.fallbackWindow.frame) - 8.0);
            [self.fallbackWindow setFrameOrigin:topRight];
        } else {
            [self.fallbackWindow center];
        }
    }
    self.fallbackWindow.title = appTitle;
    [self attachDashboardToView:self.fallbackWindow.contentView];
    [self resizeDashboard];
    [self.fallbackWindow makeKeyAndOrderFront:nil];
#if ASTER_ACCOUNTS
    [self pollAccountQuotasOnOpen:YES];
#endif
    [NSApp activateIgnoringOtherApps:YES];
}

- (WKWebView *)makeWebViewWithFrame:(NSRect)frame compact:(BOOL)compact {
    WKWebViewConfiguration *cfg = [[WKWebViewConfiguration alloc] init];
    [cfg.userContentController addScriptMessageHandler:self name:@"bridge"];
    NSData *json = [NSJSONSerialization dataWithJSONObject:self.preferences options:0 error:nil];
    NSString *prefs = [[NSString alloc] initWithData:json encoding:NSUTF8StringEncoding] ?: @"{}";
    NSString *source = [NSString stringWithFormat:@"%@window.AUH_NATIVE = true;window.AUH_PREFS = %@;",
        compact ? @"window.AUH_COMPACT = true;" : @"", prefs];
#if ASTER_ACCOUNTS
    source = [@"window.ASTER_ACCOUNTS = true;" stringByAppendingString:source];
#endif
    [cfg.userContentController addUserScript:[[WKUserScript alloc] initWithSource:source
        injectionTime:WKUserScriptInjectionTimeAtDocumentStart forMainFrameOnly:YES]];
    WKWebView *view = [[WKWebView alloc] initWithFrame:frame configuration:cfg];
    [view setValue:@(NO) forKey:@"drawsBackground"];
    view.underPageBackgroundColor = NSColor.clearColor;
    view.navigationDelegate = self;
    NSURL *resources = [NSURL fileURLWithPath:self.resDir isDirectory:YES];
    NSURL *page = [resources URLByAppendingPathComponent:compact ? @"dashboard.html" : @"explorer.html"];
    [view loadFileURL:page allowingReadAccessToURL:resources];
    return view;
}

- (void)fitExplorerToScreen {
    NSWindow *window = self.explorerWindow;
    if (!window || (window.styleMask & NSWindowStyleMaskFullScreen)) return;
    NSScreen *screen = window.screen ?: NSScreen.mainScreen;
    if (!screen) return;
    NSRect available = screen.visibleFrame;
    NSSize limit = [window contentRectForFrameRect:available].size;
    window.contentMinSize = NSMakeSize(MIN(840.0, limit.width), MIN(550.0, limit.height));
    NSRect frame = window.frame;
    frame.size.width = MIN(frame.size.width, NSWidth(available));
    frame.size.height = MIN(frame.size.height, NSHeight(available));
    frame.origin.x = MAX(NSMinX(available), MIN(frame.origin.x, NSMaxX(available) - NSWidth(frame)));
    frame.origin.y = MAX(NSMinY(available), MIN(frame.origin.y, NSMaxY(available) - NSHeight(frame)));
    if (!NSEqualRects(window.frame, frame)) [window setFrame:frame display:window.isVisible];
}

- (void)openExplorer:(NSDictionary *)selection {
    self.presentationGeneration++;
    [self.popover performClose:nil];
    [self.fallbackWindow orderOut:nil];
    if (!self.explorerWindow) {
        NSWindowStyleMask style = NSWindowStyleMaskTitled | NSWindowStyleMaskClosable |
            NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable;
        NSWindow *window = [[AUHExplorerWindow alloc] initWithContentRect:NSMakeRect(0, 0, 1120, 730)
            styleMask:style backing:NSBackingStoreBuffered defer:NO];
        [self applyGlassToWindow:window];
        self.explorerWindow = window;
        window.releasedWhenClosed = NO;
        window.delegate = self;
        window.tabbingMode = NSWindowTabbingModeDisallowed;
        [window center];
        [window setFrameAutosaveName:@"AIUsageHubExplorer"];
        self.explorerWebView = [self makeWebViewWithFrame:window.contentView.bounds compact:NO];
        self.explorerWebView.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
        [window.contentView addSubview:self.explorerWebView];
    }
    self.pendingSelection = selection;
    NSWindow *window = self.explorerWindow;
    window.title = appTitle;
    if (window.isMiniaturized) [window deminiaturize:nil];
    [self fitExplorerToScreen];
    [window makeKeyAndOrderFront:nil];
    [NSApp activateIgnoringOtherApps:YES];
    [window makeFirstResponder:self.explorerWebView];
#if ASTER_ACCOUNTS
    [self pollAccountQuotasOnOpen:YES];
#endif
    [self pushToView:self.explorerWebView];
    if (self.engineInFlight && !self.engineIncludesExplorer) self.pendingRefresh = YES;
    [self refreshDataWithSync:NO];
}

- (void)windowWillClose:(NSNotification *)notification {
    if (notification.object == self.explorerWindow) {
        self.pendingSelection = nil;
        self.explorerJSON = nil;
    }
}

- (void)windowDidDeminiaturize:(NSNotification *)notification {
    if (notification.object != self.explorerWindow || self.pendingSelection) return;
#if ASTER_ACCOUNTS
    [self pollAccountQuotasOnOpen:YES];
#endif
    if (self.engineInFlight && !self.engineIncludesExplorer) self.pendingRefresh = YES;
    [self refreshDataWithSync:NO];
}

- (void)webView:(WKWebView *)webView didFinishNavigation:(WKNavigation *)navigation {
    if (webView == self.webView) self.pageLoaded = YES;
    else if (webView == self.explorerWebView) self.explorerLoaded = YES;
    else return;
#if ASTER_ACCOUNTS
    if (webView == self.webView) self.compactAccountPicker = NO;
    else self.explorerAccountPicker = NO;
    [self publishAccountsToView:webView];
#endif
    [self pushPreferencesToView:webView];
    [self pushToView:webView];
}

- (void)webViewWebContentProcessDidTerminate:(WKWebView *)webView {
    if (webView == self.webView) self.pageLoaded = NO;
    else if (webView == self.explorerWebView) self.explorerLoaded = NO;
    [webView reload];
}

- (NSURL *)engineInterpreterURL {
    NSFileManager *fm = [NSFileManager defaultManager];
    NSArray<NSString *> *candidates = @[
        [self.resDir stringByAppendingPathComponent:@"Runtime/arm64/bin/python3"],
        [self.resDir stringByAppendingPathComponent:@"Runtime/x86_64/bin/python3"],
        [self.resDir stringByAppendingPathComponent:@"Runtime/bin/python3"],
        @"/usr/bin/python3",
        @"/opt/homebrew/bin/python3",
        @"/usr/local/bin/python3",
    ];
    for (NSString *path in candidates) {
        if ([fm isExecutableFileAtPath:path]) {
            return [NSURL fileURLWithPath:path];
        }
    }
    return [NSURL fileURLWithPath:@"/usr/bin/python3"];
}

- (BOOL)isLaunchAtLoginEnabled {
    NSString *plistPath = [NSHomeDirectory() stringByAppendingPathComponent:@"Library/LaunchAgents/io.github.ai-usage-hub.plist"];
    return [[NSFileManager defaultManager] fileExistsAtPath:plistPath];
}

- (BOOL)isDashboardVisible {
    return self.popover.isShown || (self.fallbackWindow && self.fallbackWindow.isVisible);
}

- (NSString *)totalFrom {
    NSString *value = self.preferences[@"totalFrom"];
    if (![value isKindOfClass:NSString.class] || value.length != 10 || [value hasPrefix:@"0"]) return @"";
    NSISO8601DateFormatter *formatter = [NSISO8601DateFormatter new];
    formatter.formatOptions = NSISO8601DateFormatWithFullDate;
    NSDate *date = [formatter dateFromString:value];
    return date && [[formatter stringFromDate:date] isEqualToString:value] ? value : @"";
}

- (void)refreshDataWithSync:(BOOL)forceSync {
    if (self.engineInFlight) {
        if (forceSync) self.pendingForceSync = YES;
        return;
    }
    self.engineInFlight = YES;
    BOOL includeExplorer = self.explorerWindow.isVisible || self.pendingSelection != nil;
    self.engineIncludesExplorer = includeExplorer;
    NSString *scriptPath = [self.resDir stringByAppendingPathComponent:@"engine.py"];
    NSString *dataDir = self.dataDir;
    NSString *totalFrom = [self totalFrom];
    NSString *launchFlag = [self isLaunchAtLoginEnabled] ? @"1" : @"0";
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        NSDictionary *parsedJson = nil;
        NSString *dashboardJSON = nil;
        NSString *explorerJSON = nil;
        @try {
            NSTask *task = [[NSTask alloc] init];
            task.executableURL = [self engineInterpreterURL];
            NSMutableArray *arguments = [NSMutableArray arrayWithObjects:@"-B", scriptPath, nil];
            if (forceSync) [arguments addObject:@"--sync-or"];
            if (includeExplorer) [arguments addObject:@"--explorer"];
            if (totalFrom.length) [arguments addObjectsFromArray:@[@"--total-from", totalFrom]];
            task.arguments = arguments;
            NSMutableDictionary *env = [[[NSProcessInfo processInfo] environment] mutableCopy];
            env[@"AI_USAGE_HUB_DATA_DIR"] = dataDir;
            env[@"AI_USAGE_HUB_LAUNCH_AT_LOGIN"] = launchFlag;
            if (!env[@"SSL_CERT_FILE"] && [[NSFileManager defaultManager] fileExistsAtPath:@"/etc/ssl/cert.pem"]) {
                env[@"SSL_CERT_FILE"] = @"/etc/ssl/cert.pem";
            }
            task.environment = env;

            NSPipe *pipe = [NSPipe pipe];
            task.standardOutput = pipe;
            task.standardError = [NSFileHandle fileHandleWithNullDevice];

            if ([task launchAndReturnError:nil]) {
                NSData *outData = [[pipe fileHandleForReading] readDataToEndOfFile];
                [task waitUntilExit];
                if (outData.length > 0) {
                    id obj = [NSJSONSerialization JSONObjectWithData:outData options:0 error:nil];
                    if ([obj isKindOfClass:[NSDictionary class]]) {
                        // Keep large row arrays off the main thread. WebKit can parse the
                        // engine's original JSON directly, including on settings changes.
                        NSData *summary = outData;
                        parsedJson = obj;
                        if (parsedJson[@"explorer"]) {
                            explorerJSON = [[NSString alloc] initWithData:outData encoding:NSUTF8StringEncoding];
                            NSMutableDictionary *compact = parsedJson.mutableCopy;
                            [compact removeObjectForKey:@"explorer"];
                            parsedJson = compact;
                            summary = [NSJSONSerialization dataWithJSONObject:compact options:0 error:nil];
                        }
                        dashboardJSON = [[NSString alloc] initWithData:summary encoding:NSUTF8StringEncoding];
                    }
                }
            }
        } @finally {
            dispatch_async(dispatch_get_main_queue(), ^{
                self.engineInFlight = NO;
                if (parsedJson && dashboardJSON && [totalFrom isEqualToString:[self totalFrom]]) {
#if ASTER_ACCOUNTS
                    BOOL privacyChanged = !self.latestPayload ||
                        [self.latestPayload[@"privacyMode"] boolValue] != [parsedJson[@"privacyMode"] boolValue];
#endif
                    self.latestPayload = parsedJson;
#if ASTER_ACCOUNTS
                    if (privacyChanged) {
                        [self updateAccountAppearance];
                        [self publishAccountsToView:self.webView];
                        [self publishAccountsToView:self.explorerWebView];
                    }
#endif
                    self.dashboardJSON = dashboardJSON;
                    self.explorerJSON = (self.explorerWindow.isVisible || self.pendingSelection) ? explorerJSON : nil;
                    [self updateMenuBarTitle];
                    if ([self isDashboardVisible]) [self pushToView:self.webView];
                    if (self.explorerWindow.isVisible || self.pendingSelection) [self pushToView:self.explorerWebView];
                }
                if (self.pendingForceSync || self.pendingRefresh) {
                    BOOL sync = self.pendingForceSync;
                    self.pendingForceSync = NO;
                    self.pendingRefresh = NO;
                    [self refreshDataWithSync:sync];
                }
            });
        }
    });
}

- (void)updateMenuBarTitle {
    BOOL isEn = [self.uiLang isEqualToString:@"en"];
    self.explorerWindow.title = appTitle;
    self.fallbackWindow.title = appTitle;
    if (!self.latestPayload || !self.statusItem.button) return;
    NSDictionary *scopes = self.latestPayload[@"scopes"];
    NSDictionary *scObj = scopes[self.barScope] ?: scopes[@"all"];
    NSDictionary *ranges = scObj[@"ranges"] ?: self.latestPayload[@"ranges"];

    double today = [ranges[@"today"][@"actualUSD"] doubleValue];
    double h24   = [ranges[@"24h"][@"actualUSD"] doubleValue];
    double month = [ranges[@"month"][@"actualUSD"] doubleValue];

    NSArray<NSDictionary *> *parts = nil;
    if ([self.barStyle isEqualToString:@"compact_today"]) {
        parts = @[@{@"value": AUHFormatUSD(today)}];
    } else if ([self.barStyle isEqualToString:@"compact_24h"]) {
        parts = @[@{@"value": AUHFormatUSD(h24)}];
    } else if ([self.barStyle isEqualToString:@"today_month"]) {
        parts = @[@{@"label": isEn ? @"D" : @"日", @"value": AUHFormatUSD(today)},
                  @{@"label": isEn ? @"M" : @"月", @"value": AUHFormatUSD(month)}];
    } else {
        parts = @[@{@"value": AUHFormatUSD(month)}];
    }
    NSMutableArray<NSString *> *plainParts = [NSMutableArray array];
    for (NSDictionary *part in parts) {
        NSString *label = part[@"label"];
        [plainParts addObject:[NSString stringWithFormat:@"%@$%@",
            label.length > 0 ? [label stringByAppendingString:@" "] : @"", part[@"value"]]];
    }
    NSString *txt = [plainParts componentsJoinedByString:@" · "];
    NSStatusBarButton *button = self.statusItem.button;
#if ASTER_ACCOUNTS
    NSNumber *remaining = self.accountSnapshot[@"remaining"];
    if ([self.accountSnapshot[@"showRemaining"] boolValue] && [remaining isKindOfClass:NSNumber.class]) {
        NSString *value = [NSString stringWithFormat:@"%@%%", remaining];
        parts = [parts arrayByAddingObject:@{@"percentage": @YES, @"value": value}];
        txt = [txt stringByAppendingFormat:@" · Codex %@", value];
    }
    NSString *version = [self availableReleaseVersion];
    if (version && [self.updateInfo[@"enabled"] isEqual:@YES] && ![self.updateInfo[@"dismissed"] isEqual:@YES]) {
        txt = [txt stringByAppendingFormat:isEn ? @" · Update available: v%@" : @" · 有新版本 v%@", version];
    }
#endif
    button.toolTip = [NSString stringWithFormat:@"%@ · %@", appTitle, txt];
    if (self.compactStatusItem || [self.barStyle isEqualToString:@"icon_only"]) {
        [self useCompactStatusItem];
        return;
    }

    self.statusItem.length = NSVariableStatusItemLength;
    button.imagePosition = NSNoImage;
    button.attributedTitle = AUHMenuBarTitle(parts);
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(0.18 * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
        if (!self.compactStatusItem && ![self isStatusItemVisibleOnBar]) {
            [self useCompactStatusItem];
        }
    });
}

- (void)pushPreferencesToView:(WKWebView *)view {
    if (!view || !(view == self.webView ? self.pageLoaded : self.explorerLoaded)) return;
    [view callAsyncJavaScript:@"window.AUH_PREFS = prefs; window.applyPreferences?.(prefs);"
        arguments:@{@"prefs": self.preferences} inFrame:nil inContentWorld:WKContentWorld.pageWorld completionHandler:nil];
}

- (void)pushSettings {
    [self updateMenuBarTitle];
    [self pushToView:self.webView];
    [self pushToView:self.explorerWebView];
}

- (void)pushToView:(WKWebView *)view {
    BOOL explorer = view == self.explorerWebView;
    NSString *json = explorer ? self.explorerJSON : self.dashboardJSON;
    if (!view || !(explorer ? self.explorerLoaded : self.pageLoaded)) return;
    if (!json) {
#if ASTER_ACCOUNTS
        [self publishReleaseToView:view];
#endif
        return;
    }
    NSArray *settings = @[
        self.barStyle ?: @"compact_month",
        @(self.showInDock),
        @(self.statusOccluded),
        self.barScope ?: @"all",
        self.uiLang ?: @"en"
    ];
    // Consume each drill-down once, after both the page and detailed snapshot are ready.
    NSDictionary *selection = explorer ? self.pendingSelection : nil;
    if (selection) self.pendingSelection = nil;
    [view callAsyncJavaScript:@"window.updateDashboard(JSON.parse(json), ...settings);"
                               "if (selection) window.applySelection(selection);"
        arguments:@{@"json": json, @"settings": settings, @"selection": selection ?: NSNull.null}
        inFrame:nil inContentWorld:WKContentWorld.pageWorld completionHandler:nil];
#if ASTER_ACCOUNTS
    [self publishReleaseToView:view];
#endif
}

- (void)openXaiCSVFromExplorer:(BOOL)fromExplorer {
    if (self.xaiImportInProgress) return;
    self.xaiImportInProgress = YES;
    BOOL isEnglish = [self.uiLang isEqualToString:@"en"];
    NSOpenPanel *panel = [NSOpenPanel openPanel];
    panel.appearance = [NSAppearance appearanceNamed:NSAppearanceNameDarkAqua];
    panel.allowsMultipleSelection = NO;
    panel.canChooseDirectories = NO;
    panel.canChooseFiles = YES;
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
    panel.allowedFileTypes = @[@"csv"];
#pragma clang diagnostic pop
    panel.title = isEnglish ? @"Import xAI usage" : @"导入 xAI 用量";
    panel.prompt = isEnglish ? @"Import" : @"导入";
    panel.message = isEnglish ? @"Choose the xAI unified usage CSV."
                               : @"请选择 xAI 统一用量 CSV。";
    [NSApp activateIgnoringOtherApps:YES];
    [panel beginWithCompletionHandler:^(NSModalResponse response) {
        NSString *csvPath = panel.URL.path;
        if (response != NSModalResponseOK || !csvPath) {
            self.xaiImportInProgress = NO;
            if (!fromExplorer) [self presentDashboard];
            return;
        }
        NSString *engine = [self.resDir stringByAppendingPathComponent:@"engine.py"];
        NSString *dataDir = self.dataDir;
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
            NSTask *task = [[NSTask alloc] init];
            task.executableURL = [self engineInterpreterURL];
            task.arguments = @[@"-I", @"-B", engine, @"--import-xai-csv", csvPath];
            NSMutableDictionary *env = [[[NSProcessInfo processInfo] environment] mutableCopy];
            env[@"AI_USAGE_HUB_DATA_DIR"] = dataDir;
            if (!env[@"SSL_CERT_FILE"] && [[NSFileManager defaultManager] fileExistsAtPath:@"/etc/ssl/cert.pem"]) {
                env[@"SSL_CERT_FILE"] = @"/etc/ssl/cert.pem";
            }
            task.environment = env;
            NSPipe *pipe = [NSPipe pipe];
            task.standardOutput = pipe;
            task.standardError = [NSFileHandle fileHandleWithNullDevice];
            NSError *launchError = nil;
            NSDictionary *result = nil;
            BOOL success = NO;
            if ([task launchAndReturnError:&launchError]) {
                NSData *output = [[pipe fileHandleForReading] readDataToEndOfFile];
                [task waitUntilExit];
                id decoded = output.length ? [NSJSONSerialization JSONObjectWithData:output options:0 error:nil] : nil;
                if ([decoded isKindOfClass:[NSDictionary class]]) {
                    result = decoded;
                    success = task.terminationStatus == 0 && result[@"imported"] != nil;
                }
            }
            dispatch_async(dispatch_get_main_queue(), ^{
                self.xaiImportInProgress = NO;
                NSAlert *alert = [NSAlert new];
                alert.window.appearance = [NSAppearance appearanceNamed:NSAppearanceNameDarkAqua];
                if (success) {
                    alert.messageText = isEnglish ? @"xAI CSV imported" : @"xAI CSV 导入完成";
                    long inserted = [result[@"imported"] integerValue];
                    long duplicates = [result[@"duplicate"] integerValue];
                    long skipped = [result[@"other"] integerValue] + [result[@"nonToken"] integerValue];
                    alert.informativeText = [NSString stringWithFormat:
                        isEnglish ? @"%ld new token records, %ld already imported, %ld without supported token counts."
                                  : @"新增 %ld 条 token 记录，%ld 条已导入，%ld 条无可导入的 token。",
                        inserted, duplicates, skipped];
                } else {
                    alert.messageText = isEnglish ? @"xAI CSV import failed" : @"xAI CSV 导入失败";
                    alert.informativeText = result[@"error"] ?: launchError.localizedDescription ?:
                        (isEnglish ? @"The usage engine returned no result." : @"统计引擎未返回导入结果。");
                }
                [alert runModal];
                if (self.engineInFlight) self.pendingRefresh = YES;
                if (fromExplorer) [self refreshDataWithSync:NO];
                else [self presentDashboard];
            });
        });
    }];
}

- (void)userContentController:(WKUserContentController *)userContentController
      didReceiveScriptMessage:(WKScriptMessage *)message {
    if (!message.frameInfo.isMainFrame || !message.webView) return;
    BOOL fromExplorer = message.webView == self.explorerWebView;
    if (!fromExplorer && message.webView != self.webView) return;
    if (![message.body isKindOfClass:[NSDictionary class]]) return;
    NSDictionary *body = message.body;
    NSString *action = body[@"action"];
    if (![action isKindOfClass:NSString.class]) return;

#if ASTER_ACCOUNTS
    if ([action hasPrefix:@"account"] || [action isEqualToString:@"releaseUpdate"]) {
        NSURL *document = message.webView.URL;
        NSString *file = fromExplorer ? @"explorer.html" : @"dashboard.html";
        if (!document.isFileURL || ![document.path isEqualToString:[self.resDir stringByAppendingPathComponent:file]]) return;
        if ([action isEqualToString:@"releaseUpdate"]) {
            NSString *request = body[@"value"];
            if (![request isKindOfClass:NSString.class]) return;
            if ([request isEqualToString:@"open"]) {
                NSString *version = [self availableReleaseVersion];
                if (version) {
                    NSString *url = [@"https://github.com/BeztBL/Aster/releases/tag/v" stringByAppendingString:version];
                    [[NSWorkspace sharedWorkspace] openURL:[NSURL URLWithString:url]];
                }
            } else if ([@[@"check", @"enable", @"disable", @"dismiss"] containsObject:request]) {
                [self runReleaseAction:request];
            }
        } else if ([action isEqualToString:@"accountPicker"]) {
            if (![body[@"value"] isKindOfClass:NSNumber.class]) return;
            BOOL shown = [body[@"value"] boolValue];
            if (fromExplorer) self.explorerAccountPicker = shown;
            else self.compactAccountPicker = shown;
            if (shown) [self pollAccountQuotasOnOpen:YES];
        } else if ([action isEqualToString:@"accountRefresh"]) {
            [self.accounts refresh];
        } else if ([action isEqualToString:@"accountManage"] || [action isEqualToString:@"accountSwitch"]) {
            id value = body[@"value"];
            if (!fromExplorer) {
                if (self.popover.isShown) [self.popover performClose:nil];
                [self.fallbackWindow orderOut:nil];
            }
            dispatch_async(dispatch_get_main_queue(), ^{
                if ([action isEqualToString:@"accountManage"]) [self.accounts manage];
                else if ([value isKindOfClass:NSString.class]) [self.accounts switchTo:value];
            });
        }
        return;
    }
#endif
    if ([action isEqualToString:@"openExplorer"] && !fromExplorer) {
        NSDictionary *requested = [body[@"value"] isKindOfClass:NSDictionary.class] ? body[@"value"] : @{};
        NSMutableDictionary *selection = [NSMutableDictionary dictionary];
        for (NSString *key in @[@"scope", @"account", @"range", @"gran", @"metric", @"view", @"section"]) {
            id value = requested[key];
            if ([value isKindOfClass:NSString.class] || value == NSNull.null) selection[key] = value;
        }
        [self openExplorer:selection];
    } else if ([action isEqualToString:@"setPreferences"]) {
        NSDictionary *prefs = body[@"value"];
        if (![prefs isKindOfClass:NSDictionary.class] || ![NSJSONSerialization isValidJSONObject:prefs]
            || ![NSPropertyListSerialization propertyList:prefs isValidForFormat:NSPropertyListBinaryFormat_v1_0]
            || [self.preferences isEqualToDictionary:prefs]) return;
        NSString *oldTotalFrom = [self totalFrom];
        self.preferences = prefs;
#if ASTER_ACCOUNTS
        [self updateAccountAppearance];
#endif
        [NSUserDefaults.standardUserDefaults setObject:prefs forKey:@"preferencesV1"];
        [self pushPreferencesToView:self.webView];
        [self pushPreferencesToView:self.explorerWebView];
        if (![oldTotalFrom isEqualToString:[self totalFrom]]) {
            if (self.engineInFlight) self.pendingRefresh = YES;
            else [self refreshDataWithSync:NO];
        }
    } else if ([action isEqualToString:@"dashboardHeight"] && !fromExplorer) {
        NSNumber *number = [body[@"value"] isKindOfClass:[NSNumber class]] ? body[@"value"] : nil;
        CGFloat height = ceil(number.doubleValue);
        if (height >= 100.0 && height <= 10000.0 && fabs(self.dashboardHeight - height) >= 1.0) {
            self.dashboardHeight = height;
            [self resizeDashboard];
        }
    } else if ([action isEqualToString:@"refresh"]) {
        [self refreshDataWithSync:NO];
    } else if ([action isEqualToString:@"syncOpenRouter"]) {
        [self refreshDataWithSync:YES];
    } else if ([action isEqualToString:@"setLang"]) {
        NSString *val = body[@"value"];
        if ([val isKindOfClass:[NSString class]] && val.length > 0) {
            self.uiLang = val;
            [[NSUserDefaults standardUserDefaults] setObject:val forKey:@"uiLangV2"];
            [self pushSettings];
        }
    } else if ([action isEqualToString:@"setBarStyle"]) {
        NSString *val = body[@"value"];
        if ([val isKindOfClass:[NSString class]] && val.length > 0) {
            self.barStyle = val;
            self.compactStatusItem = NO;
            [[NSUserDefaults standardUserDefaults] setObject:val forKey:@"barStyleV2"];
            [self pushSettings];
        }
    } else if ([action isEqualToString:@"setBarScope"]) {
        NSString *val = body[@"value"];
        if ([val isKindOfClass:[NSString class]] && val.length > 0) {
            self.barScope = val;
            [[NSUserDefaults standardUserDefaults] setObject:val forKey:@"barScopeV2"];
            [self pushSettings];
        }
    } else if ([action isEqualToString:@"setShowInDock"]) {
        BOOL show = [body[@"value"] boolValue];
        self.showInDock = show;
        [[NSUserDefaults standardUserDefaults] setBool:show forKey:@"showInDock"];
        [NSApp setActivationPolicy:show ? NSApplicationActivationPolicyRegular : NSApplicationActivationPolicyAccessory];
        if (show) [NSApp activateIgnoringOtherApps:YES];
        [self pushSettings];
    } else if ([action isEqualToString:@"setLaunchAtLogin"]) {
        BOOL enabled = [body[@"value"] boolValue];
        [self setLaunchAtLogin:enabled];
        if (self.engineInFlight) self.pendingRefresh = YES;
        [self refreshDataWithSync:NO];
    } else if ([action isEqualToString:@"importXaiCsv"]) {
        [self openXaiCSVFromExplorer:fromExplorer];
    } else if ([action isEqualToString:@"openPricing"]) {
        NSString *p = [self.dataDir stringByAppendingPathComponent:@"pricing.json"];
        [[NSWorkspace sharedWorkspace] openURL:[NSURL fileURLWithPath:p]];
    } else if ([action isEqualToString:@"openReport"] || [action isEqualToString:@"openXaiEvents"]) {
        BOOL wantXaiAnchor = [action isEqualToString:@"openXaiEvents"];
        NSString *scriptPath = [self.resDir stringByAppendingPathComponent:@"engine.py"];
        NSURL *interpURL = [self engineInterpreterURL];
        NSString *dataDir = self.dataDir;
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
            NSTask *task = [[NSTask alloc] init];
            task.executableURL = interpURL;
            task.arguments = @[@"-B", scriptPath, @"--html"];
            NSMutableDictionary *env = [[[NSProcessInfo processInfo] environment] mutableCopy];
            env[@"AI_USAGE_HUB_DATA_DIR"] = dataDir;
            if (!env[@"SSL_CERT_FILE"] && [[NSFileManager defaultManager] fileExistsAtPath:@"/etc/ssl/cert.pem"]) {
                env[@"SSL_CERT_FILE"] = @"/etc/ssl/cert.pem";
            }
            task.environment = env;
            task.standardOutput = [NSPipe pipe];
            task.standardError = [NSPipe pipe];
            if ([task launchAndReturnError:nil]) {
                [task waitUntilExit];
            }
            dispatch_async(dispatch_get_main_queue(), ^{
                NSString *rep = [dataDir stringByAppendingPathComponent:@"usage_report.html"];
                NSURLComponents *url = [NSURLComponents componentsWithURL:[NSURL fileURLWithPath:rep]
                                                       resolvingAgainstBaseURL:NO];
                if (wantXaiAnchor) url.fragment = @"xai-events";
                [[NSWorkspace sharedWorkspace] openURL:url.URL];
            });
        });
    } else if ([action isEqualToString:@"quit"]) {
        [NSApp terminate:nil];
    }
}

- (void)setLaunchAtLogin:(BOOL)enabled {
    NSString *plistPath = [NSHomeDirectory() stringByAppendingPathComponent:@"Library/LaunchAgents/io.github.ai-usage-hub.plist"];
    NSFileManager *fm = [NSFileManager defaultManager];
    if (enabled) {
        NSString *execPath = [[NSBundle mainBundle] executablePath] ?: @"/Applications/AIUsageHub.app/Contents/MacOS/AIUsageHub";
        NSDictionary *dict = @{
            @"Label": @"io.github.ai-usage-hub",
            @"ProgramArguments": @[execPath],
            @"RunAtLoad": @YES,
            @"KeepAlive": @NO,
        };
        NSData *plistData = [NSPropertyListSerialization dataWithPropertyList:dict
                                                                       format:NSPropertyListXMLFormat_v1_0
                                                                      options:0
                                                                        error:nil];
        if (plistData) {
            [fm createDirectoryAtPath:[plistPath stringByDeletingLastPathComponent]
          withIntermediateDirectories:YES
                           attributes:nil
                                error:nil];
            [plistData writeToFile:plistPath atomically:YES];
        }
    } else {
        [fm removeItemAtPath:plistPath error:nil];
    }
}

@end

int main(int argc, const char * argv[]) {
    @autoreleasepool {
        NSApplication *app = [NSApplication sharedApplication];
        [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
        AppDelegate *delegate = [[AppDelegate alloc] init];
        app.delegate = delegate;
        [app run];
    }
    return 0;
}
