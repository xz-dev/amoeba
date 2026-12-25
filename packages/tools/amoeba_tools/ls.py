"""Serve explicitly selected document services over LSP stdio."""

import os
import re
from bisect import bisect_right
from urllib.parse import urlsplit

from amoeba_sdk import Span, Unsupported
from lsprotocol import types as lsp
from pygls.exceptions import JsonRpcException, JsonRpcInvalidParams
from pygls.lsp.server import LanguageServer
from pygls.uris import to_fs_path
from pygls.workspace.position_codec import PositionCodec

from .document import Service, View


class _Buffer:
    def __init__(self, view: View, codec: PositionCodec):
        self.view = view
        self.codec = codec
        # Keep original code-point offsets, including both halves of CRLF.
        self.starts = [0, *(m.end() for m in re.finditer(r'\r\n?|\n', view.text))]

    def offset(self, position: lsp.Position) -> int:
        line = position.line
        if not 0 <= line < len(self.starts):
            raise JsonRpcInvalidParams('位置超出本版文档')
        start = self.starts[line]
        text = self.view.text
        end = self.starts[line + 1] if line + 1 < len(self.starts) else len(text)
        body = text[start:end].rstrip('\r\n')
        column = min(position.character, self.codec.client_num_units(body))
        return start + self.codec.position_from_client_units([body], lsp.Position(0, column)).character

    def position(self, offset: int) -> lsp.Position:
        line = bisect_right(self.starts, offset) - 1
        prefix = self.view.text[self.starts[line]:offset].removesuffix('\r')
        return lsp.Position(line, self.codec.client_num_units(prefix))

    def range(self, span: Span) -> lsp.Range:
        if span.source != self.view.source or not 0 <= span.start <= span.end <= len(self.view.text):
            raise ValueError('无法在本版文档定位')
        return lsp.Range(self.position(span.start), self.position(span.end))


def serve(service: Service) -> None:
    server = LanguageServer('amoeba', '0.1.0', text_document_sync_kind=lsp.TextDocumentSyncKind.Full)
    versions: dict[str, int] = {}
    buffers: dict[str, _Buffer] = {}

    def update(uri: str, version: int, text: str | None):
        if uri in versions and version <= versions[uri]:
            return
        parts = urlsplit(uri)
        if parts.scheme != 'file' or not parts.path.startswith('/') or parts.query or parts.fragment:
            return
        if parts.netloc.lower() not in ('', 'localhost'):
            return
        source = to_fs_path('file://' + parts.path)
        if not source or not os.path.isabs(source) or source.startswith('//'):
            return
        # Never serve the previous view if inspection of the new draft fails.
        versions[uri] = version
        buffers.pop(uri, None)
        if text is None:
            return
        view = service.inspect(text, source)
        buffer = _Buffer(view, server.workspace.position_codec)
        buffers[uri] = buffer
        diagnostics = [lsp.Diagnostic(range=buffer.range(d.span), message=d.message, code=d.code)
                       for d in view.diagnostics]
        server.text_document_publish_diagnostics(lsp.PublishDiagnosticsParams(uri, diagnostics, version))

    @server.feature(lsp.TEXT_DOCUMENT_DID_OPEN)
    def opened(params: lsp.DidOpenTextDocumentParams):
        doc = params.text_document
        update(doc.uri, doc.version, doc.text)

    @server.feature(lsp.TEXT_DOCUMENT_DID_CHANGE)
    def changed(params: lsp.DidChangeTextDocumentParams):
        doc = params.text_document
        if doc.uri in versions and params.content_changes:
            last = params.content_changes[-1]
            text = last.text if isinstance(last, lsp.TextDocumentContentChangeWholeDocument) else None
            update(doc.uri, doc.version, text)

    @server.feature(lsp.TEXT_DOCUMENT_DID_CLOSE)
    def closed(params: lsp.DidCloseTextDocumentParams):
        uri = params.text_document.uri
        buffers.pop(uri, None)
        if (version := versions.pop(uri, None)) is not None:
            server.text_document_publish_diagnostics(lsp.PublishDiagnosticsParams(uri, [], version))

    @server.feature(lsp.TEXT_DOCUMENT_COMPLETION)
    def completion(params: lsp.CompletionParams):
        if buffer := buffers.get(params.text_document.uri):
            labels = buffer.view.completions_at(buffer.offset(params.position))
            return [lsp.CompletionItem(label=label) for label in labels]
        return None

    @server.feature(lsp.TEXT_DOCUMENT_DEFINITION)
    def definition(params: lsp.DefinitionParams):
        uri = params.text_document.uri
        if buffer := buffers.get(uri):
            span = buffer.view.definition_at(buffer.offset(params.position))
            if span and span.source == buffer.view.source:
                return lsp.Location(uri, buffer.range(span))
        return None

    @server.feature(lsp.TEXT_DOCUMENT_FORMATTING)
    def formatting(params: lsp.DocumentFormattingParams):
        buffer = buffers.get(params.text_document.uri)
        if buffer is None:
            raise JsonRpcInvalidParams('未打开本地文档或缺少当前全文')
        try:
            text = service.format(buffer.view)
        except Unsupported as error:
            raise JsonRpcException(str(error), code=lsp.LSPErrorCodes.RequestFailed) from error
        if text == buffer.view.text:
            return []
        end = buffer.position(len(buffer.view.text))
        return [lsp.TextEdit(lsp.Range(lsp.Position(0, 0), end), text)]

    server.start_io()
