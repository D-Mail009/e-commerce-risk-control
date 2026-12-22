import { http } from './client.js'

const path = no => '/cases/' + encodeURIComponent(no)
export const listCases = params => http.get('/cases', { params })
export const getCaseDetail = no => http.get(path(no))
export const listCaseAuditTrail = (no, params) => http.get(path(no) + '/audit-trail', { params })
export const claimCase = (no, data) => http.post(path(no) + '/claim', data)
export const releaseCase = (no, data) => http.post(path(no) + '/release', data)
export const disposeCase = (no, data) => http.post(path(no) + '/dispose', data)
export const reopenCase = (no, data) => http.post(path(no) + '/reopen', data)
export const reverseCase = (no, data) => http.post(path(no) + '/reverse', data)
export const confirmBlacklist = (no, data) => http.post(path(no) + '/blacklist-confirm', data)
export const archiveCase = (no, data) => http.post(path(no) + '/archive', data)
