/* Draws the screen of ui.c with the controls of macOS. Dark mode, big text and VoiceOver come from the system: this file only says which label belongs to which field. */
#import <AppKit/AppKit.h>
#include "ui.h"
#include <fcntl.h>
#include <spawn.h>
#include <stdio.h>
#include <unistd.h>

extern char **environ;

@interface UlfStack : NSStackView
@end
@implementation UlfStack
- (BOOL)isFlipped { return YES; }
@end

/* One thing on the screen, with what the program last said about it. */
@interface UlfPart : NSObject
@property int kind, nth;
@property (strong) NSString *label, *value;
@property (strong) NSView *view;       /* what stands in the window */
@property (strong) NSControl *control;  /* the button, field or switch itself */
@end
@implementation UlfPart
@end

@interface UlfWindow : NSObject <NSWindowDelegate, NSApplicationDelegate, NSTextFieldDelegate>
@end

static NSWindow *window;
static UlfStack *root;
static UlfWindow *boss;
static NSMutableArray<UlfPart *> *parts;
static __weak UlfPart *typing;  /* the field that the last change came from */
static int watcher = -1, hidden;

static NSString *str(words w) { return [[NSString alloc] initWithBytes:w.p length:w.n encoding:NSUTF8StringEncoding] ?: @"?"; }
static NSData *raw(NSString *s) { return [s dataUsingEncoding:NSUTF8StringEncoding allowLossyConversion:YES] ?: [NSData data]; }

static void tell(UlfPart *p, NSString *text) {
    NSData *l = raw(p.label), *t = raw(text);
    ui_event(p.kind, l.bytes, l.length, p.nth, t.bytes, t.length);
}

static void mark(NSTextField *f, NSString *why) {
    f.textColor = why ? NSColor.systemRedColor : NSColor.controlTextColor;
    f.toolTip = why;
    f.accessibilityHelp = why;
}

@implementation UlfWindow
- (BOOL)windowShouldClose:(NSWindow *)w { ui_closed(); return NO; }
- (NSApplicationTerminateReply)applicationShouldTerminate:(NSApplication *)app {
    NSAppleEventDescriptor *e = NSAppleEventManager.sharedAppleEventManager.currentAppleEvent;
    if ([e attributeDescriptorForKeyword:'why?']) { ui_goodbye(); return NSTerminateNow; }  /* the person logs out or shuts down */
    ui_closed();  /* the program goes on behind its window, and ends by itself */
    return NSTerminateCancel;
}
- (BOOL)applicationSupportsSecureRestorableState:(NSApplication *)app { return YES; }
- (UlfPart *)of:(id)control {
    for (UlfPart *p in parts) if (p.control == control) return p;
    return nil;
}
- (void)pressed:(id)sender {
    UlfPart *p = [self of:sender];
    typing = nil;  /* whatever this does to a field, the field must show it */
    if (p) tell(p, @"");
}
- (void)controlTextDidChange:(NSNotification *)n {
    NSTextField *f = n.object;
    UlfPart *p = [self of:f];
    if (!p || ((NSTextView *)f.currentEditor).hasMarkedText) return;  /* a character that is made of several keys is not ready yet */
    NSMutableData *d = [raw(f.stringValue) mutableCopy];
    size_t size = ui_clean(p.kind, d.mutableBytes, d.length);
    d.length = size;
    NSString *clean = [[NSString alloc] initWithData:d encoding:NSUTF8StringEncoding] ?: @"";
    if (![clean isEqualToString:f.stringValue]) f.stringValue = clean;
    typing = p;
    int64_t v;
    BOOL good = p.kind == TEXT || ui_number(d.bytes, d.length, &v);
    mark(f, good ? nil : @"This is not a whole number, so it is not used");
    if (good) tell(p, clean);
}
- (void)controlTextDidEndEditing:(NSNotification *)n {
    UlfPart *p = [self of:n.object];
    if (!p) return;
    if (typing == p) typing = nil;
    if (![p.control.stringValue isEqualToString:p.value]) p.control.stringValue = p.value;
    mark((NSTextField *)p.control, nil);
}
@end

static NSMenuItem *entry(NSMenu *m, NSString *name, SEL what, NSString *key) { return [m addItemWithTitle:name action:what keyEquivalent:key]; }

static void menus(void) {
    NSString *name = NSProcessInfo.processInfo.processName;
    NSMenu *bar = [NSMenu new], *app = [NSMenu new], *edit = [[NSMenu alloc] initWithTitle:@"Edit"], *win = [[NSMenu alloc] initWithTitle:@"Window"];
    entry(app, [@"Hide " stringByAppendingString:name], @selector(hide:), @"h");
    [app addItem:NSMenuItem.separatorItem];
    entry(app, [@"Quit " stringByAppendingString:name], @selector(terminate:), @"q");
    entry(edit, @"Undo", @selector(undo:), @"z");
    entry(edit, @"Redo", @selector(redo:), @"Z");
    [edit addItem:NSMenuItem.separatorItem];
    entry(edit, @"Cut", @selector(cut:), @"x");
    entry(edit, @"Copy", @selector(copy:), @"c");
    entry(edit, @"Paste", @selector(paste:), @"v");
    entry(edit, @"Select All", @selector(selectAll:), @"a");
    entry(win, @"Minimize", @selector(performMiniaturize:), @"m");
    entry(win, @"Close", @selector(performClose:), @"w");
    for (NSMenu *m in @[app, edit, win]) {
        NSMenuItem *i = [NSMenuItem new];
        i.submenu = m;
        [bar addItem:i];
    }
    NSApp.mainMenu = bar;
}

/* If this program crashes, or stops because of an overflow, its window just disappears. So a small helper waits for its end, and says it when nobody said goodbye. */
static void watch(void) {
    int two[2];
    if (watcher >= 0 || pipe(two)) return;
    fcntl(two[1], F_SETFD, FD_CLOEXEC);
    posix_spawn_file_actions_t a;
    posix_spawn_file_actions_init(&a);
    posix_spawn_file_actions_adddup2(&a, two[0], 0);
    posix_spawn_file_actions_addclose(&a, two[0]);
    posix_spawn_file_actions_addopen(&a, 1, "/dev/null", O_WRONLY, 0);
    posix_spawn_file_actions_addopen(&a, 2, "/dev/null", O_WRONLY, 0);
    char *name = (char *)NSProcessInfo.processInfo.processName.UTF8String;
    char *args[] = { "sh", "-c", "read ok || exec osascript -e 'on run a' -e 'display alert (item 1 of a) & \" stopped\" message \"Something happened that its code cannot handle, like a number that got too big. "
                     "What you entered is gone. To see the reason and the line, start it with: ulf run\" as critical' -e 'end run' \"$1\"", "sh", name, 0 };
    pid_t pid;
    if (!posix_spawn(&pid, "/bin/sh", &a, 0, args, environ)) watcher = two[1]; else close(two[1]);
    posix_spawn_file_actions_destroy(&a);
    close(two[0]);
}
void ui_goodbye(void) {
    if (watcher >= 0) { (void)!write(watcher, "ok\n", 3); close(watcher); }
    watcher = -1;
}

static void mac_open(const char *title, int w, int h, int hide) {
    @autoreleasepool {
        hidden = hide;
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:hidden ? NSApplicationActivationPolicyProhibited : NSApplicationActivationPolicyRegular];
        boss = boss ?: [UlfWindow new];
        NSApp.delegate = boss;
        menus();
        static BOOL launched;
        if (!launched && !hidden) [NSApp finishLaunching];
        launched = YES;
        parts = [NSMutableArray new];
        window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, w, h) styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable
                                               backing:NSBackingStoreBuffered defer:YES];
        window.releasedWhenClosed = NO;
        window.title = [NSString stringWithUTF8String:title] ?: @"";
        window.delegate = boss;
        window.contentMinSize = NSMakeSize(200, 100);
        window.autorecalculatesKeyViewLoop = YES;
        root = [UlfStack new];
        root.orientation = NSUserInterfaceLayoutOrientationVertical;
        root.alignment = NSLayoutAttributeLeading;
        root.spacing = 12;
        root.edgeInsets = NSEdgeInsetsMake(20, 20, 20, 20);
        root.translatesAutoresizingMaskIntoConstraints = NO;
        NSScrollView *scroll = [NSScrollView new];  /* what does not fit can be scrolled */
        scroll.hasVerticalScroller = YES;
        scroll.drawsBackground = NO;
        scroll.documentView = root;
        window.contentView = scroll;
        [root.widthAnchor constraintEqualToAnchor:scroll.contentView.widthAnchor].active = YES;
        [root.topAnchor constraintEqualToAnchor:scroll.contentView.topAnchor].active = YES;
        [root.leadingAnchor constraintEqualToAnchor:scroll.contentView.leadingAnchor].active = YES;
        [window center];
        if (!hidden) watch();
    }
}

static UlfPart *make(item *x) {
    UlfPart *p = [UlfPart new];
    p.kind = x->kind, p.nth = x->nth, p.label = str(x->label), p.value = @"";
    if (x->kind == ROW || x->kind == COLUMN) {
        UlfStack *s = [UlfStack new];
        s.orientation = x->kind == ROW ? NSUserInterfaceLayoutOrientationHorizontal : NSUserInterfaceLayoutOrientationVertical;
        s.alignment = x->kind == ROW ? NSLayoutAttributeCenterY : NSLayoutAttributeLeading;
        s.spacing = 12;
        p.view = s;
    } else if (x->kind == LABEL) {
        NSTextField *l = [NSTextField wrappingLabelWithString:p.label];
        l.selectable = NO;
        p.view = l;
    } else if (x->kind == BUTTON) {
        p.view = p.control = [NSButton buttonWithTitle:p.label target:boss action:@selector(pressed:)];
    } else {
        NSControl *c;
        if (x->kind == SWITCH) {
            c = [NSSwitch new];
            c.target = boss;
            c.action = @selector(pressed:);
        } else {
            NSTextField *f = [NSTextField textFieldWithString:@""];
            f.delegate = boss;
            f.cell.usesSingleLineMode = YES;
            f.cell.scrollable = YES;
            [f.widthAnchor constraintGreaterThanOrEqualToConstant:140].active = YES;
            c = f;
        }
        c.accessibilityLabel = p.label;
        NSTextField *name = [NSTextField labelWithString:p.label];
        name.accessibilityElement = NO;  /* VoiceOver reads it with the field already */
        UlfStack *s = [UlfStack new];
        s.spacing = 8;
        [s addArrangedSubview:name];
        [s addArrangedSubview:c];
        p.view = s;
        p.control = c;
    }
    return p;
}

static void mac_show(void) {
    @autoreleasepool {
        NSMutableArray<UlfPart *> *next = [NSMutableArray new], *old = [parts mutableCopy];
        BOOL moved = parts.count != (NSUInteger)ui_now.n;
        for (int i = 0; i < ui_now.n; i++) {
            item *x = ui_now.p + i;
            UlfPart *p = nil;
            NSString *label = str(x->label);
            if (x->kind == LABEL && i < (int)parts.count && parts[i].kind == LABEL && [old containsObject:parts[i]]) {
                p = parts[i];  /* a label in the same place only gets new words */
                if (![p.label isEqualToString:label]) { p.label = label; ((NSTextField *)p.view).stringValue = label; }
            }
            for (UlfPart *o in p ? @[] : old) if (o.kind == x->kind && o.nth == x->nth && [o.label isEqualToString:label] && !(x->kind == LABEL)) { p = o; break; }
            p = p ?: make(x);
            [old removeObject:p];
            p.nth = x->nth;
            moved |= !moved && parts[i] != p;
            [next addObject:p];
        }
        static int *levels, count;  /* the same parts at other depths are another screen */
        if (count != ui_now.n) moved = YES;
        for (int i = 0; !moved && i < count; i++) moved = levels[i] != ui_now.p[i].depth;
        if (moved) {
            NSResponder *first = window.firstResponder;
            NSText *editor = [first isKindOfClass:NSText.class] ? (NSText *)first : nil;
            UlfPart *busy = editor ? [boss of:editor.delegate] : [boss of:first];
            NSRange where = editor ? editor.selectedRange : NSMakeRange(0, 0);
            NSString *half = editor ? [editor.string copy] : nil;
            UlfPart *was = typing;
            parts = next;
            for (UlfPart *p in next) if (p.kind == ROW || p.kind == COLUMN) for (NSView *v in [((UlfStack *)p.view).arrangedSubviews copy]) [v removeFromSuperview];
            for (NSView *v in [root.arrangedSubviews copy]) [v removeFromSuperview];
            NSMutableArray<UlfStack *> *open = [NSMutableArray arrayWithObject:root];
            levels = realloc(levels, sizeof(int) * (size_t)(ui_now.n + 1));
            count = ui_now.n;
            for (int i = 0; i < count; i++) {
                levels[i] = ui_now.p[i].depth;
                while ((int)open.count > levels[i] + 1) [open removeLastObject];
                [open.lastObject addArrangedSubview:next[i].view];
                if (next[i].kind == ROW || next[i].kind == COLUMN) [open addObject:(UlfStack *)next[i].view];
            }
            [window recalculateKeyViewLoop];
            if (busy && [next containsObject:busy]) {  /* a person who is typing goes on typing */
                [window makeFirstResponder:busy.control];
                NSText *e = busy.control.currentEditor;
                if (e && half) {
                    e.string = half;
                    e.selectedRange = NSMakeRange(MIN(where.location, half.length), where.location + where.length <= half.length ? where.length : 0);
                }
                typing = was;
            }
        }
        parts = next;
        for (int i = 0; i < ui_now.n; i++) {
            item *x = ui_now.p + i;
            UlfPart *p = next[i];
            if (x->kind == SWITCH) ((NSSwitch *)p.control).state = x->number ? NSControlStateValueOn : NSControlStateValueOff;
            if (x->kind != NUMBER && x->kind != TEXT) continue;
            NSTextField *f = (NSTextField *)p.control;
            p.value = str(x->value);
            NSData *d = raw(f.stringValue);
            int64_t v;
            BOOL means = x->kind == TEXT ? [f.stringValue isEqualToString:p.value] : ui_number(d.bytes, d.length, &v) && v == x->number;
            if (typing == p) mark(f, means ? nil : [NSString stringWithFormat:@"The program has \"%@\" here", p.value]);  /* the text stays while a person types */
            else if (!means || !f.currentEditor) {
                if (![f.stringValue isEqualToString:p.value]) f.stringValue = p.value;
                mark(f, nil);
            }
        }
        if (!hidden && !window.visible) {
            [window makeKeyAndOrderFront:nil];
            [NSApp activateIgnoringOtherApps:YES];
        }
    }
}

static void mac_wait(void) {
    @autoreleasepool {
        NSEvent *e = [NSApp nextEventMatchingMask:NSEventMaskAny untilDate:NSDate.distantFuture inMode:NSDefaultRunLoopMode dequeue:YES];
        if (e) [NSApp sendEvent:e];
        [NSApp updateWindows];
    }
}

static void mac_close(void) {
    @autoreleasepool {
        ui_goodbye();
        window.delegate = nil;
        parts = nil;
        [window orderOut:nil];
        [window close];
        window = nil, root = nil;
        if (!hidden) [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
        for (NSEvent *e; (e = [NSApp nextEventMatchingMask:NSEventMaskAny untilDate:nil inMode:NSDefaultRunLoopMode dequeue:YES]); ) [NSApp sendEvent:e];
    }
}

static int mac_act(int i, const char *text, size_t n) {
    @autoreleasepool {
        UlfPart *p = parts[i];
        if (p.kind == BUTTON || p.kind == SWITCH) { [(NSButton *)p.control performClick:nil]; return 1; }
        if (![window makeFirstResponder:p.control]) return 0;
        NSTextView *e = (NSTextView *)p.control.currentEditor;
        NSString *s = [[NSString alloc] initWithBytes:text length:n encoding:NSUTF8StringEncoding];
        if (!e || !s) return 0;
        NSPasteboard *board = [NSPasteboard pasteboardWithUniqueName];  /* the way pasted text comes in, without touching the person's own clipboard */
        [board setString:s forType:NSPasteboardTypeString];
        [e selectAll:nil];
        if (n) [e readSelectionFromPasteboard:board type:NSPasteboardTypeString]; else [e delete:nil];
        [board releaseGlobally];
        return 1;
    }
}

static void mac_look(void) {
    @autoreleasepool {
        for (UlfPart *p in parts) {
            int depth = 1;
            for (NSView *v = p.view.superview; v && v != root; v = v.superview) depth++;
            printf("%*s", 2 * depth, "");
            if (p.kind == LABEL) printf("label \"%s\"\n", ((NSTextField *)p.view).stringValue.UTF8String);
            if (p.kind == BUTTON) printf("button \"%s\"\n", ((NSButton *)p.control).title.UTF8String);
            if (p.kind == NUMBER) printf("number \"%s\" = %s", p.control.accessibilityLabel.UTF8String, p.control.stringValue.UTF8String);
            if (p.kind == TEXT) printf("text \"%s\" = \"%s\"", p.control.accessibilityLabel.UTF8String, p.control.stringValue.UTF8String);
            if (p.kind == NUMBER || p.kind == TEXT) printf("%s%s\n", p.control.currentEditor ? "  (typing here)" : "", p.control.toolTip ? [NSString stringWithFormat:@"  (red: %@)", p.control.toolTip].UTF8String : "");
            if (p.kind == SWITCH) printf("switch \"%s\" = %s\n", p.control.accessibilityLabel.UTF8String, ((NSSwitch *)p.control).state == NSControlStateValueOn ? "on" : "off");
            if (p.kind == ROW || p.kind == COLUMN) puts(p.kind == ROW ? "row" : "column");
        }
        NSMutableArray *order = [NSMutableArray new];
        NSView *first = nil;
        for (UlfPart *p in parts) if ((p.kind == NUMBER || p.kind == TEXT)) { first = p.control; break; }
        NSView *v = first;
        for (int i = 0; v && i < 1000; i++) {
            for (UlfPart *p in parts) if (p.control == v) [order addObject:p.label];
            v = v.nextKeyView;
            if (v == first) break;
        }
        if (order.count) printf("  tab order: %s\n", [order componentsJoinedByString:@", "].UTF8String);
    }
}

const ui_back ui_mac = { mac_open, mac_show, mac_wait, mac_close, mac_act, mac_look };
