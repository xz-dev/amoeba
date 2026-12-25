-- Run with nvim --headless -u NONE -i NONE -n -l editor.lua in an empty fixture directory.
local api = vim.api
local exe = assert(vim.env.AMOEBA)
local cases = {
  python = {
    dialect = 'amoeba-example-python:same', ext = 'py', comment = '#',
    header = 'def 选𐐀(结果, 备用):', guard = '  结果?', exit = '  return 备用',
    short = { 'def 选(查, 查询):', '    return 查' },
  },
  c = {
    dialect = 'amoeba-example-c:same', base = 'amoeba-frontend:parse', ext = 'c', comment = '//',
    header = 'Result 选(Result 结果, Result 备用) {', guard = '  结果?;', exit = '  return 备用;',
    short = { 'Result 选(Result 查, Result 查询) {', '    return 查;', '}' },
  },
  factory = {
    dialect = 'amoeba-frontend:factory', ext = 'al', comment = '//',
    header = '选(结果, 备用) {', guard = '  if 结果.failed { return 结果 }', exit = '  return 备用',
    short = { '选(查, 查询) {', '    return 查', '}' },
  },
}
local scoped = vim.env.AMOEBA_CASE == 'scoped'
local case = assert(cases[scoped and 'factory' or vim.env.AMOEBA_CASE or 'python'])
local dialect = scoped and 'amoeba-cli:scoped' or case.dialect
local config = dofile('neovim.lua')(exe, dialect, case.base)
local publish = 'textDocument/publishDiagnostics'
local format = 'textDocument/formatting'
local diagnose = config.handlers[publish]
local last, context
config.handlers[publish] = function(err, report, ctx)
  diagnose(err, report, ctx)
  last, context = report, ctx
end

local path = vim.fn.getcwd() .. '/选择 订单.' .. case.ext
local original = { case.comment .. ' 🧭 选谁？', case.header, '  ' .. case.comment .. ' 结果?', case.guard, case.exit }
if case.ext ~= 'py' then table.insert(original, '}') end
local cursor = vim.fn.strchars(case.guard:match('^(.-)结果'))
assert(vim.fn.writefile(original, path) == 0)
vim.cmd('edit ' .. vim.fn.fnameescape(path))
local buf = api.nvim_get_current_buf()
local function text()
  return table.concat(api.nvim_buf_get_lines(buf, 0, -1, false), '\n') .. '\n'
end
local function until_ok(what, ready)
  assert(vim.wait(10000, ready, 10), 'timed out: ' .. what .. ' ' .. vim.inspect(last))
end
local function latest()
  until_ok('diagnostics', function()
    return last and last.version == vim.lsp.util.buf_versions[buf]
  end)
end
local function replace(line, value)
  last = nil
  api.nvim_buf_set_lines(buf, line - 1, line, false, {value})
  latest()
end
local function cli(expected, formatted, column, line)
  local at = (line or 4) .. ':' .. (column or cursor + 1)
  local args = {exe, 'document', path, '--trusted-dialect', dialect, '--stdin', '--at', at, '--json'}
  if case.base then vim.list_extend(args, {'--trusted-base', case.base}) end
  if formatted then table.insert(args, '--formatted') end
  local run = vim.system(args, {stdin = text(), text = true}):wait(10000)
  assert(run.code == expected, vim.inspect(run))
  return vim.json.decode(run.stdout)
end
local id = assert(vim.lsp.start(config))
local client = assert(vim.lsp.get_client_by_id(id))
local doc = {uri = vim.uri_from_bufnr(buf)}
local function request(method, params)
  local response = assert(client:request_sync(method, params, 10000, buf))
  assert(not response.err, vim.inspect(response.err))
  return response.result
end
local function position(line, chars)
  local byte = vim.str_byteindex(line, 'utf-32', chars)
  return vim.str_utfindex(line, client.offset_encoding, byte)
end
local function check_names(name)
  local answer = cli(0)
  local query = {textDocument = doc, position = {line = 3, character = cursor}}
  local location = request('textDocument/definition', query)
  assert(location.uri == doc.uri, vim.inspect(location))
  local header = api.nvim_buf_get_lines(buf, 1, 2, false)[1]
  local def = answer.definition
  local start = def.column - 1
  assert(location.range.start.line == def.line - 1 and def.line == 2)
  assert(location.range.start.character == position(header, start))
  assert(location.range['end'].character == position(header, start + def['end'] - def.start))
  assert(def['end'] - def.start == vim.fn.strchars(name))
  local function check_completion(expected)
    local items = request('textDocument/completion', query)
    local labels = vim.tbl_map(function(item) return item.label end, items)
    assert(vim.deep_equal(labels, expected) and vim.tbl_contains(labels, name), vim.inspect(labels))
  end
  check_completion(answer.completions)
  local line = api.nvim_buf_get_lines(buf, 3, 4, false)[1]
  query.position.character = position(line, cursor + 1)
  check_completion(cli(0, false, cursor + 2).completions)
  return answer.version
end

latest()
assert(#last.diagnostics == 0)
local first = check_names('结果')
if case.ext == 'al' then
  replace(4, '  if 结果 . 失败() { return 结果 }')
  assert(check_names('结果') ~= first)
end
if scoped then
  -- Move just the activation boundary. The declaration being queried does not change.
  local rule = '写法(符号,原写法){return {别名=[{符号,原写法,首选=true}]}}'
  local head = 'syntax 写法(符号="⋎",原写法="∨") {'
  local body = '选择(申请: 布尔 || 自然数, 备用){return 申请 || 备用} // ||'
  local function draft(lines)
    last = nil
    api.nvim_buf_set_lines(buf, 0, -1, false, lines)
    latest()
  end
  local function check_rule(active)
    draft({rule, active and head or head .. '}', body, active and '}' or ''})
    assert(#last.diagnostics == 0)
    local chars = vim.fn.strchars(body:match('^(.-return )'))
    local query = {textDocument = doc, position = {line = 2, character = position(body, chars)}}
    local answer = cli(0, true, chars + 1, 3)
    local location = request('textDocument/definition', query)
    assert(location.range.start.line == 2 and location.range.start.character == position(body, answer.definition.column - 1))
    local labels = vim.tbl_map(function(item) return item.label end, request('textDocument/completion', query))
    assert(vim.deep_equal(labels, answer.completions) and vim.tbl_contains(labels, '申请'))
    local edits = request(format, {textDocument = doc, options = {tabSize = 4, insertSpaces = true}})
    assert(#edits == 1 and edits[1].newText == answer.formatted)
    local expected = active and '申请 ⋎ 备用' or '申请 ∨ 备用'
    assert(answer.formatted:find('布尔 ∪ 自然数, 备用){return ' .. expected .. '} // ||', 1, true))
    return answer.version
  end
  local enabled = check_rule(true)
  assert(check_rule(false) ~= enabled)
  draft({rule, head .. '}', (body:gsub('申请 || 备用', '申请 ⋎ 备用'))})
  local problem = cli(1, true, 1, 3)
  assert(problem.format_issue and problem.diagnostics[1].code == last.diagnostics[1].code)
  assert(last.diagnostics[1].range.start.character == position(body, problem.diagnostics[1].column - 1))
  assert(check_rule(true) == enabled)
end
api.nvim_buf_set_lines(buf, 0, -1, false, case.short)
latest()
local at_end = {line = 1, character = position('    return 查', 12)}
local words = request('textDocument/completion', {textDocument = doc, position = at_end})
assert(vim.tbl_contains(vim.tbl_map(function(item) return item.label end, words), '查询'), vim.inspect(words))
api.nvim_buf_set_lines(buf, 0, -1, false, original)
latest()
local delayed
assert(client:request(format, {textDocument = doc, options = {tabSize = 4, insertSpaces = true}},
  function(err, edits, ctx) delayed = {err = err, edits = edits, ctx = ctx} end, buf))
until_ok('formatting', function() return delayed end)
assert(not delayed.err and #delayed.edits > 0)
assert(delayed.edits[1].newText == cli(0, true).formatted)
replace(2, (case.header:gsub('结果', '查询结果')))
local problem = cli(1).diagnostics[1]
local old, old_context = last, context
local issue = old.diagnostics[1]
assert(issue.code == problem.code and issue.message == problem.message)
assert(issue.range.start.line == problem.line - 1 and issue.range.start.character == problem.column - 1)
assert(#vim.diagnostic.get(buf) == #old.diagnostics and #old.diagnostics > 0)
local invalid = '  查询结果??'
replace(4, invalid)
problem = cli(1).diagnostics[1]
issue = last.diagnostics[1]
assert(issue.range.start.line == problem.line - 1 and problem.line == 4)
assert(issue.range.start.character == position(invalid, problem.column - 1))
local bad_text = text()
local rejected = assert(client:request_sync(format,
  {textDocument = doc, options = {tabSize = 4, insertSpaces = true}}, 10000, buf))
assert(rejected.err and rejected.err.code == -32803 and text() == bad_text, vim.inspect(rejected))
replace(4, (case.guard:gsub('结果', '查询结果')))
assert(#vim.diagnostic.get(buf) == 0 and check_names('查询结果') ~= first)
local fixed = text()
assert(delayed.ctx.version ~= last.version and old.version ~= last.version)
-- Deliver the real earlier replies to the shipped handlers, after correction.
diagnose(nil, old, old_context)
config.handlers[format](delayed.err, delayed.edits, delayed.ctx)
assert(text() == fixed and #vim.diagnostic.get(buf) == 0)
local expected = cli(0, true).formatted
local indent = case.ext == 'al' and '\t' or '    '
assert(expected ~= fixed and expected:find(indent .. case.comment .. ' 结果?', 1, true))
vim.lsp.buf.format({bufnr = buf, id = id, async = true, timeout_ms = 10000})
until_ok('current edit', function() return text() == expected end)
latest()
assert(#request(format, {textDocument = doc, options = {tabSize = 4, insertSpaces = true}}) == 0)
assert(vim.deep_equal(vim.fn.readfile(path), original))
last = nil
api.nvim_buf_set_lines(buf, 0, -1, false, original)
latest()
assert(check_names('结果') == first)
-- Undo restores content, not the version of the first formatting request.
config.handlers[format](delayed.err, delayed.edits, delayed.ctx)
assert(vim.deep_equal(api.nvim_buf_get_lines(buf, 0, -1, false), original))
vim.cmd('silent write')
assert(vim.deep_equal(vim.fn.readfile(path), original) and check_names('结果') == first)
client:stop()
until_ok('shutdown', function() return client:is_stopped() end)
print('Neovim: ' .. dialect .. ' unsaved rename, diagnostics, definition, completion, stale replies and formatting OK')
