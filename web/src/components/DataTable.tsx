import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableContainer from "@mui/material/TableContainer";
import TableHead from "@mui/material/TableHead";
import TableRow from "@mui/material/TableRow";
import Typography from "@mui/material/Typography";
import type { ReportTable } from "../api/client";

// Cells are rendered as text children, so React escapes them (ADR 0025).
export function DataTable({ table }: { table: ReportTable }) {
  const align = (index: number) => (table.numeric[index] === true ? "right" : "left");
  return (
    <TableContainer>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
        {table.caption}
      </Typography>
      <Table size="small" aria-label={table.name}>
        <TableHead>
          <TableRow>
            {table.columns.map((column, index) => (
              <TableCell key={column} align={align(index)}>
                {column}
              </TableCell>
            ))}
          </TableRow>
        </TableHead>
        <TableBody>
          {table.rows.map((row) => (
            <TableRow key={row.join("\u0000")}>
              {row.map((cell, index) => (
                <TableCell key={`${table.columns[index] ?? index}`} align={align(index)}>
                  {cell}
                </TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </TableContainer>
  );
}
