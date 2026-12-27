-- The ERP's tables. PostgreSQL runs this once, when its data directory is empty.
CREATE SCHEMA erp;

CREATE TABLE erp.supplier (
    cnpj varchar(14) PRIMARY KEY,
    name text NOT NULL,
    active boolean NOT NULL DEFAULT true
);

CREATE TABLE erp.purchase_order (
    order_number text PRIMARY KEY,
    supplier_cnpj varchar(14) NOT NULL REFERENCES erp.supplier,
    status text NOT NULL CHECK (status IN ('open', 'closed', 'cancelled')),
    total numeric(14, 2) NOT NULL
);

CREATE TABLE erp.order_line (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_number text NOT NULL REFERENCES erp.purchase_order,
    item text NOT NULL,
    quantity numeric(14, 3) NOT NULL,
    unit_price numeric(14, 4) NOT NULL
);

CREATE TABLE erp.receipt (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_number text NOT NULL REFERENCES erp.purchase_order,
    item text NOT NULL,
    quantity numeric(14, 3) NOT NULL
);

CREATE TABLE erp.payable (
    payable_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    write_key text NOT NULL UNIQUE,
    supplier_cnpj varchar(14) NOT NULL REFERENCES erp.supplier,
    invoice_number text NOT NULL,
    -- No reference: an approver may accept an invoice with a wrong order number
    order_number text,
    amount numeric(14, 2) NOT NULL,
    payment_date date NOT NULL
);
