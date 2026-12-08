" Project recording management for Vim 8+.
if exists('g:loaded_project_recording')
  finish
endif
let g:loaded_project_recording = 1

" Resolve the installation path while sourcing this file, not inside a call.
let s:helper = fnamemodify(expand('<sfile>:p'), ':h:h') . '/python/vim_recording.py'

function! s:Run(action, files) abort
  let l:python = get(g:, 'project_recording_python', 'python3')
  if !executable(l:python)
    echohl ErrorMsg
    echomsg 'ProjectRecording: python3 was not found.'
    echohl None
    return
  endif
  if !filereadable(s:helper)
    echohl ErrorMsg
    echomsg 'ProjectRecording: install the whole plugin directory, including python/.'
    echohl None
    return
  endif

  let l:argv = [l:python, s:helper, a:action, '--directory', getcwd()]
  if !empty(a:files)
    call add(l:argv, '--')
    for l:file in a:files
      call add(l:argv, l:file)
    endfor
  endif
  let l:cmd = join(map(copy(l:argv), 'shellescape(v:val)'), ' ') . ' 2>&1'
  let l:output = system(l:cmd)
  let l:failed = v:shell_error
  if l:failed
    echohl ErrorMsg
  endif
  for l:line in split(l:output, "\n")
    echomsg l:line
  endfor
  echohl None
endfunction

" Add one completed recording, including recordings made by the old wrapper.
command! -nargs=1 -complete=file ProjectRecordingAppend call <SID>Run('append', [<f-args>])

" Pick up any completed project sessions that have not yet been appended.
command! ProjectRecordingMerge call <SID>Run('merge', [])

" Show the pinned project root, cumulative recording, and active session.
command! ProjectRecordingInfo call <SID>Run('info', [])
