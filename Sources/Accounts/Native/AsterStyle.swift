import AppKit
import SwiftUI
import SwitcherCore

typealias ViewState<Value> = SwiftUI.State<Value>

enum AsterStyle {
    static let ink = Color(red: 0.976, green: 0.984, blue: 1)
    static let muted = Color(red: 0.765, green: 0.814, blue: 0.91)
    static let blue = Color(red: 0.66, green: 0.78, blue: 1)
    static let mint = Color(red: 0.485, green: 0.86, blue: 0.795)
    static let violet = Color(red: 0.78, green: 0.72, blue: 0.995)
    static let rose = Color(red: 1, green: 0.65, blue: 0.72)
    static let warm = Color(red: 1, green: 0.82, blue: 0.65)
    static let night = Color(red: 0.043, green: 0.064, blue: 0.13)
    static let panel = Color(red: 0.096, green: 0.137, blue: 0.22)

    static let alpine = image("alpine")
    static let orbit = image("orbit")
    private static func image(_ name: String) -> NSImage? {
        guard let url = Bundle.main.url(forResource: name, withExtension: "jpg", subdirectory: "assets") else { return nil }
        return NSImage(contentsOf: url)
    }
}

private struct WindowMaterial: NSViewRepresentable {
    func makeNSView(context: Context) -> NSVisualEffectView {
        let view = NSVisualEffectView()
        view.material = .hudWindow
        view.blendingMode = .behindWindow
        view.state = .active
        return view
    }
    func updateNSView(_ view: NSVisualEffectView, context: Context) {}
}

struct AsterSurface<Content: View>: View {
    let clarity: Double
    @ViewBuilder var content: () -> Content
    @Environment(\.accessibilityReduceTransparency) private var solid

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 6) {
                if let orbit = AsterStyle.orbit {
                    Image(nsImage: orbit).resizable().frame(width: 17, height: 17)
                        .clipShape(RoundedRectangle(cornerRadius: 5)).accessibilityHidden(true)
                }
                Text("Aster").font(.system(size: 12, weight: .semibold))
            }
            .foregroundStyle(AsterStyle.ink.opacity(0.91))
            .frame(maxWidth: .infinity).frame(height: 34)
            content()
        }
        .foregroundStyle(AsterStyle.ink)
        .tint(AsterStyle.blue)
        .background {
            ZStack {
                if !solid { WindowMaterial() }
                AsterStyle.night.opacity(solid ? 1 : 1 - clarity * 0.54)
                LinearGradient(colors: [Color(red: 0.12, green: 0.2, blue: 0.36).opacity(0.55),
                    Color(red: 0.045, green: 0.076, blue: 0.17).opacity(0.61),
                    Color(red: 0.098, green: 0.10, blue: 0.22).opacity(0.62)], startPoint: .topLeading, endPoint: .bottomTrailing)
                if let sky = AsterStyle.alpine, !solid {
                    GeometryReader { proxy in
                        let width = max(proxy.size.width * 1.4, 785)
                        Image(nsImage: sky).resizable()
                            .frame(width: width, height: width / 3)
                            .offset(x: proxy.size.width - width)
                            .mask(LinearGradient(colors: [.white, .white, .clear], startPoint: .top, endPoint: .bottom))
                    }
                    .clipped().opacity(0.65)
                }
                LinearGradient(colors: [AsterStyle.blue.opacity(0.16), .clear,
                    AsterStyle.violet.opacity(0.05)], startPoint: .topLeading, endPoint: .bottomTrailing)
            }
            .allowsHitTesting(false)
        }
        .environment(\.colorScheme, .dark)
        .ignoresSafeArea()
    }
}

private struct GlassPane: ViewModifier {
    let radius: CGFloat
    let accent: Color?
    @Environment(\.accessibilityReduceTransparency) private var solid

    func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
        return content
            .background {
                shape.fill(AsterStyle.panel.opacity(solid ? 1 : 0.53))
                    .overlay(shape.fill(LinearGradient(colors: [(accent ?? .white).opacity(accent == nil ? 0.078 : 0.2),
                        (accent ?? .white).opacity(accent == nil ? 0.016 : 0.065)],
                        startPoint: .topLeading, endPoint: .bottomTrailing)))
                    .overlay(shape.strokeBorder(LinearGradient(colors: [(accent ?? .white).opacity(accent == nil ? 0.24 : 0.56),
                        (accent ?? .white).opacity(accent == nil ? 0.08 : 0.28)],
                        startPoint: .topLeading, endPoint: .bottomTrailing), lineWidth: 0.85))
            }
    }
}

extension View {
    func asterGlass(_ radius: CGFloat = 16, accent: Color? = nil) -> some View {
        modifier(GlassPane(radius: radius, accent: accent))
    }
}

struct AsterButton: ButtonStyle {
    enum Kind { case primary, secondary, danger, icon, subtle }
    let kind: Kind
    init(_ kind: Kind = .secondary) { self.kind = kind }
    @Environment(\.isEnabled) private var enabled
    @ViewState private var hover = false

    func makeBody(configuration: Configuration) -> some View {
        let shape = RoundedRectangle(cornerRadius: 10, style: .continuous)
        let fill: Color = switch kind {
        case .primary: AsterStyle.blue
        case .secondary: AsterStyle.blue.opacity(0.14)
        case .danger: AsterStyle.rose.opacity(0.13)
        case .icon, .subtle: .clear
        }
        let ink: Color = switch kind {
        case .primary: AsterStyle.night
        case .danger: AsterStyle.rose
        case .icon: AsterStyle.muted
        default: AsterStyle.blue
        }
        return configuration.label
            .font(.system(size: kind == .icon ? 14 : 12.5, weight: .semibold))
            .foregroundStyle(ink)
            .padding(.horizontal, kind == .icon ? 0 : (kind == .subtle ? 6 : 14))
            .frame(minWidth: kind == .icon ? 30 : nil, minHeight: kind == .icon ? 30 : 32)
            .background(shape.fill(fill).overlay(shape.fill(Color.white.opacity(enabled && hover ? 0.11 : 0))))
            .contentShape(shape)
            .opacity(!enabled ? 0.42 : configuration.isPressed ? 0.72 : 1)
            .onHover { hover = $0 }
    }
}

struct AsterIconButton: View {
    let symbol: String
    let title: String
    let action: () -> Void
    var body: some View {
        Button(action: action) { Image(systemName: symbol) }
            .buttonStyle(AsterButton(.icon)).help(title).accessibilityLabel(title)
    }
}

struct ProfileSymbol: View {
    let api: Bool
    var active = false
    var size: CGFloat = 32
    var body: some View {
        let accent = active ? AsterStyle.mint : api ? AsterStyle.violet : AsterStyle.blue
        Image(systemName: api ? "chevron.left.forwardslash.chevron.right" : "person")
            .font(.system(size: size * 0.45, weight: .medium))
            .foregroundStyle(accent).frame(width: size, height: size)
            .background(accent.opacity(0.135), in: Circle())
            .accessibilityHidden(true)
    }
}
