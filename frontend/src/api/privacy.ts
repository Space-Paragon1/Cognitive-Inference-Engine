/* Privacy actions from Settings: export and delete.
   Export downloads what the engine writes: everything it stores about the
   student as JSON, and the whole timeline as CSV for a spreadsheet.
   TODO(backend): the engine has no delete-account endpoint yet, so delete is a
   stub that changes nothing and says so. */
import { getExport, getTimelineCsv } from "./client";

export interface DataExport {
  json: string;
  csv: string;
}

export async function exportMyData(): Promise<DataExport> {
  const [json, csv] = await Promise.all([getExport(), getTimelineCsv()]);
  return { json, csv };
}

export class NotAvailableError extends Error {
  constructor() {
    super("Deleting all data needs an engine endpoint that does not exist yet.");
    this.name = "NotAvailableError";
  }
}

/** TODO(backend): DELETE /auth/me (or similar) that removes sessions, events, tasks, settings and the account. */
export async function deleteMyData(): Promise<never> {
  throw new NotAvailableError();
}
