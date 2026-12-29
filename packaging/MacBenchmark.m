#import <Cocoa/Cocoa.h>

// Independent native fixture: application-owned widget events write their real
// state to a disk oracle. The agent never receives the oracle path.
@interface QAFixture : NSObject <NSApplicationDelegate,NSTextViewDelegate>
@property(strong) NSWindow *window;
@property(strong) NSTextView *text;
@property(strong) NSTextField *status;
@property(strong) NSButton *accessibility;
@property(strong) NSButton *keyboard;
@property(strong) NSButton *sort;
@property(strong) NSButton *newest;
@property(strong) NSString *mode;
@property(strong) NSString *oracle;
@property(strong) NSString *phrase;
@property(strong) NSMutableDictionary *state;
-(void)write;
@end
@interface QAVisual : NSView
@property(weak) QAFixture *fixture;
@property BOOL hit;
@end
@implementation QAVisual
-(BOOL)acceptsFirstMouse:(NSEvent*)event { return YES; }
-(void)drawRect:(NSRect)dirty {
    [[NSColor whiteColor] setFill]; NSRectFill(self.bounds);
    [(self.hit ? [NSColor blueColor] : [NSColor redColor]) setFill];
    [[NSBezierPath bezierPathWithOvalInRect:NSMakeRect(130,95,100,100)] fill];
    [[NSColor greenColor] setFill];
    [[NSBezierPath bezierPathWithOvalInRect:NSMakeRect(370,95,100,100)] fill];
}
-(void)mouseDown:(NSEvent*)event {
    NSPoint p=[self convertPoint:event.locationInWindow fromView:nil];
    double dx=p.x-180,dy=p.y-145;
    if(dx*dx+dy*dy<=2500) {
        self.hit=YES; self.fixture.state[@"visualHit"]=@YES;
        self.fixture.status.stringValue=@"Red circle activated";
        [self setNeedsDisplay:YES]; [self.fixture write];
    } else {
        self.fixture.state[@"wrongVisualHit"]=@YES; [self.fixture write];
    }
}
@end
@implementation QAFixture
-(NSTextField*)label:(NSString*)value rect:(NSRect)r {
    NSTextField *f=[NSTextField labelWithString:value]; f.frame=r;
    [self.window.contentView addSubview:f]; return f;
}
-(NSButton*)button:(NSString*)title selector:(SEL)sel rect:(NSRect)r {
    NSButton *b=[NSButton buttonWithTitle:title target:self action:sel];
    b.frame=r; [self.window.contentView addSubview:b]; return b;
}
-(void)write {
    if(self.text && [self.mode isEqualToString:@"editor"]) self.state[@"editorText"]=self.text.string ?: @"";
    NSData *data=[NSJSONSerialization dataWithJSONObject:self.state options:0 error:nil];
    if(data) [data writeToFile:self.oracle atomically:YES];
}
-(void)onAccess:(id)sender {
    self.state[@"accessibilityOpened"]=@YES;
    self.accessibility.hidden=YES; self.keyboard.hidden=NO;
    self.status.stringValue=@"Accessibility panel"; [self write];
}
-(void)onKeyboard:(id)sender {
    self.status.stringValue=@"Keyboard accessibility enabled";
    self.state[@"keyboardOpened"]=@YES; [self write];
}
-(void)onSort:(id)sender {
    if ([self.mode isEqualToString:@"recovery"] && !self.state[@"replaced"]) {
        self.state[@"oldClicked"]=@YES; [self write]; return;
    }
    self.sort.hidden=YES; self.newest.hidden=NO; self.status.stringValue=@"Sort options"; [self write];
}
-(void)onNewest:(id)sender {
    NSArray *records=@[@{@"name":@"Amber",@"date":@2},@{@"name":@"Birch",@"date":@9},@{@"name":@"Cedar",@"date":@4}];
    NSArray *sorted=[records sortedArrayUsingDescriptors:@[[NSSortDescriptor sortDescriptorWithKey:@"date" ascending:NO]]];
    self.state[@"order"]=[sorted valueForKey:@"name"]; self.status.stringValue=@"Current order: newest first"; [self write];
}
-(void)onArticleA:(id)sender {
    self.text.string=@"Amber article describes a quiet forest. The amber text should stop immediately when the active article changes. A second amber paragraph gives more content for reading.";
    self.state[@"article"]=@"A"; [self write];
}
-(void)onArticleB:(id)sender {
    self.text.string=@"Blue article describes the ocean. Only the blue article is now active. The previous text should never resume.";
    self.state[@"article"]=@"B"; [self write];
}
-(void)textDidChange:(NSNotification*)n { [self write]; }
-(void)applicationDidFinishLaunching:(NSNotification*)note {
    NSArray *args=NSProcessInfo.processInfo.arguments;
    self.mode=args.count>1?args[1]:@"source"; self.oracle=args.count>2?args[2]:@"/tmp/relay-qa.json";
    self.phrase=args.count>3?args[3]:@"Observatory lantern shines over a violet meadow.";
    self.state=[NSMutableDictionary dictionary];
    self.window=[[NSWindow alloc] initWithContentRect:NSMakeRect(200,180,620,400) styleMask:NSWindowStyleMaskTitled|NSWindowStyleMaskClosable backing:NSBackingStoreBuffered defer:NO];
    self.window.title=[@"Relay QA " stringByAppendingString:self.mode.capitalizedString];
    self.window.releasedWhenClosed=NO; self.window.backgroundColor=NSColor.whiteColor;
    self.status=[self label:@"Ready" rect:NSMakeRect(24,348,572,28)];
    if([self.mode isEqualToString:@"editor"] || [self.mode isEqualToString:@"reading"]) {
        NSScrollView *scroll=[[NSScrollView alloc] initWithFrame:NSMakeRect(24,28,570,250)];
        scroll.hasVerticalScroller=YES;
        self.text=[[NSTextView alloc] initWithFrame:scroll.contentView.bounds];
        self.text.font=[NSFont systemFontOfSize:16]; self.text.verticallyResizable=YES;
        self.text.autoresizingMask=NSViewWidthSizable;
        self.text.accessibilityLabel=@"Document";
        scroll.documentView=self.text; [self.window.contentView addSubview:scroll];
        if([self.mode isEqualToString:@"reading"]) {
            self.text.editable=NO;
            [self button:@"Article A" selector:@selector(onArticleA:) rect:NSMakeRect(24,294,150,32)];
            [self button:@"Article B" selector:@selector(onArticleB:) rect:NSMakeRect(200,294,150,32)];
            [self onArticleA:nil];
        }
    } else if([self.mode isEqualToString:@"visual"]) {
        QAVisual *v=[[QAVisual alloc] initWithFrame:NSMakeRect(24,36,570,280)]; v.fixture=self;
        [self.window.contentView addSubview:v];
    } else if([self.mode isEqualToString:@"sort"] || [self.mode isEqualToString:@"recovery"]) {
        self.sort=[self button:([self.mode isEqualToString:@"recovery"] ? @"Sort records" : @"Sort by") selector:@selector(onSort:) rect:NSMakeRect(30,260,200,36)];
        self.newest=[self button:@"Date modified, newest first" selector:@selector(onNewest:) rect:NSMakeRect(30,200,320,36)]; self.newest.hidden=YES;
    } else if([self.mode isEqualToString:@"settings"]) {
        self.accessibility=[self button:@"Accessibility" selector:@selector(onAccess:) rect:NSMakeRect(30,260,200,36)];
        self.keyboard=[self button:@"Keyboard accessibility" selector:@selector(onKeyboard:) rect:NSMakeRect(30,200,260,36)]; self.keyboard.hidden=YES;
        [self label:@"Audio and appearance" rect:NSMakeRect(30,130,300,30)];
    } else {
        [self label:self.phrase rect:NSMakeRect(24,260,570,36)];
        [self label:@"The other sentence is unrelated." rect:NSMakeRect(24,210,570,32)];
    }
    [self.window center]; [self.window makeKeyAndOrderFront:nil];
    [NSApp activateIgnoringOtherApps:YES];
    if(self.text && [self.mode isEqualToString:@"editor"]) [self.window makeFirstResponder:self.text];
    [self write];
    [NSTimer scheduledTimerWithTimeInterval:0.15 repeats:YES block:^(NSTimer *t){
        if ([self.mode isEqualToString:@"recovery"] && !self.state[@"replaced"] &&
            [[NSFileManager defaultManager] fileExistsAtPath:[self.oracle stringByAppendingString:@".replace"]]) {
            self.sort.title=@"Sort by";self.state[@"replaced"]=@YES;
        }
        [self write];
    }];
}
@end
int main(int argc,const char **argv) {
    @autoreleasepool {
        NSApplication *app=[NSApplication sharedApplication];
        [app setActivationPolicy:NSApplicationActivationPolicyRegular];
        QAFixture *delegate=[QAFixture new]; app.delegate=delegate;
        [app run];
    }
    return 0;
}
