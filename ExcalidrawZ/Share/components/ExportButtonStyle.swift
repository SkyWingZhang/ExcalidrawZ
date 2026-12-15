//
//  ExportButtonStyle.swift
//  ExcalidrawZ
//
//  Created by Chocoford on 9/16/25.
//

import SwiftUI

struct ExportButtonStyle: ButtonStyle {
    @Environment(\.isEnabled) private var isEnabled
    
    @State private var isHovered = false
    
    let size: CGFloat = 86
    
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .foregroundStyle(isEnabled ? .primary : .secondary)
            .padding()
            .frame(width: size, height: size)
            .background {
                let shape = RoundedRectangle(cornerRadius: 12)
                let fill = backgroundStyle(isPressed: configuration.isPressed)

                if #available(macOS 26.0, iOS 26.0, *) {
                    shape.fill(fill)
                        .glassEffect(.clear, in: shape)
                } else {
                    ZStack {
                        shape.fill(fill)

                        if #available(macOS 13.0, iOS 17.0, *) {
                            shape.stroke(.separator, lineWidth: 0.5)
                        } else {
                            shape.stroke(.gray, lineWidth: 0.5)
                        }
                    }
                }
            }
            .contentShape(Rectangle())
            .onHover { isHovered = $0 }
            .animation(.default, value: isHovered)
    }

    private func backgroundStyle(isPressed: Bool) -> AnyShapeStyle {
        guard isEnabled else { return AnyShapeStyle(Color.clear) }
        if isPressed {
            return AnyShapeStyle(Color.gray.opacity(0.4))
        }
        return AnyShapeStyle(isHovered ? Material.ultraThick : Material.regular)
    }
}
