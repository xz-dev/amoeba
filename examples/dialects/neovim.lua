-- Explicit client configuration for Neovim. Opening a file does not select a plugin.
local function current(buf, client, version)
  return buf and vim.api.nvim_buf_is_loaded(buf) and vim.lsp.buf_is_attached(buf, client)
    and version ~= nil and version == vim.lsp.util.buf_versions[buf]
end

return function(amoeba, dialect, base)
  local cmd = { amoeba, 'lsp', '--trusted-dialect', dialect }
  if base then vim.list_extend(cmd, { '--trusted-base', base }) end
  return {
    name = 'amoeba:' .. dialect .. ':' .. (base or ''),
    cmd = cmd,
    flags = { debounce_text_changes = 0 },
    handlers = {
      ['textDocument/publishDiagnostics'] = function(err, report, ctx)
        if err or not report then return end
        local buf = vim.fn.bufnr(vim.uri_to_fname(report.uri))
        if buf >= 0 and current(buf, ctx.client_id, report.version) then
          vim.lsp.diagnostic.on_publish_diagnostics(nil, report, ctx)
        end
      end,
      -- TextEdit has no version field. Use the version captured when Neovim sent the request.
      ['textDocument/formatting'] = function(err, edits, ctx)
        if not current(ctx.bufnr, ctx.client_id, ctx.version) then return end
        if err then
          vim.notify(err.message, vim.log.levels.WARN)
        elseif edits and #edits > 0 then
          local client = vim.lsp.get_client_by_id(ctx.client_id)
          vim.lsp.util.apply_text_edits(edits, ctx.bufnr, client.offset_encoding)
        end
      end,
    },
  }
end
