//
//  ExcalidrawServer.swift
//  ExcalidrawZ
//
//  Created by Dove Zachary on 2024/8/9.
//

import Foundation
import FlyingFox
import FlyingSocks

import ChocofordUI

struct ExcalidrawServerLogger: Logging {
    func logDebug(_ debug: @autoclosure () -> String) {
            
    }
    
    func logInfo(_ info: @autoclosure () -> String) {
        
    }
    
    func logWarning(_ warning: @autoclosure () -> String) {
        
    }
    
    func logError(_ error: @autoclosure () -> String) {
        
    }
    
    func logCritical(_ critical: @autoclosure () -> String) {
        
    }
}

class ExcalidrawServer {
    #if LOCAL_MACOS_BUILD
    static let port: UInt16 = 8488
    let server = HTTPServer(
        address: try! sockaddr_in.inet(ip4: "127.0.0.1", port: ExcalidrawServer.port),
        logger: ExcalidrawServerLogger()
    )
    #elseif DEBUG
    static let port: UInt16 = 8486
    let server = HTTPServer(port: ExcalidrawServer.port, logger: ExcalidrawServerLogger())
    #else
    static let port: UInt16 = 8487
    let server = HTTPServer(port: ExcalidrawServer.port, logger: ExcalidrawServerLogger())
    #endif
    init(autoStart: Bool = true) {
        if isPreview { return }
        if autoStart {
            Task {
                try? await self.start()
            }
        }
    }
    
    deinit {
        let server = self.server
        Task {
            await server.stop()
        }
    }
    
    func start() async throws {
        await server.appendRoute(
            "GET /*",
            to: .directory(
                for: .main,
                subPath: "excalidraw-latest",
                serverPath: ""
            )
        )
        try await server.run()
    }
    
    
    func stop() async {
        await server.stop()
    }
}
