import pyodbc
import re
from tabulate import tabulate
import spacy

# --------------------------
# 1. CONNECT TO SQL SERVER
# --------------------------
conn = pyodbc.connect(
    "DRIVER={ODBC Driver 17 for SQL Server};"
    "SERVER=localhost;"
    "DATABASE=AdventureWorks2017;"
    "Trusted_Connection=yes;"
)
cursor = conn.cursor()
print("Connected to AdventureWorks ✔")

# --------------------------
# 2. LOAD NLP MODEL
# --------------------------
nlp = spacy.load("en_core_web_sm")

# --------------------------
# 3. LOAD ALL TABLES & COLUMNS
# --------------------------
def get_all_tables_and_columns(cursor):
    tables_columns = {}
    cursor.execute("""
        SELECT TABLE_SCHEMA, TABLE_NAME, COLUMN_NAME
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_CATALOG='AdventureWorks2016'
        ORDER BY TABLE_SCHEMA, TABLE_NAME;
    """)
    for schema, table, column in cursor.fetchall():
        full_table_name = f"{schema}.{table}"
        tables_columns.setdefault(full_table_name, []).append(column)
    return tables_columns

tables_columns = get_all_tables_and_columns(cursor)

# --------------------------
# 4. NLP INTENT DETECTION
# --------------------------
def detect_intent(query):
    q = query.lower()
    if any(w in q for w in ["insert", "add", "create"]):
        return "insert"
    if any(w in q for w in ["update", "modify", "change"]):
        return "update"
    if any(w in q for w in ["delete", "remove"]):
        return "delete"
    if any(w in q for w in ["sum", "total", "avg", "average", "min", "max", "count", "sales", "order"]):
        return "aggregate"
    elif any(w in q for w in ["employee", "staff", "worker"]):
        return "employee"
    elif any(w in q for w in ["product", "item"]):
        return "product"
    elif any(w in q for w in ["category", "subcategory"]):
        return "category"
    elif any(w in q for w in ["customer", "buyer", "client"]):
        return "customer"
    else:
        return "select"

# --------------------------
# 5. AGGREGATE SQL GENERATOR
# --------------------------
def aggregate_sql(query):
    query_lower = query.lower()
    top_n = None
    match = re.search(r"top\s+(\d+)", query_lower)
    if match:
        top_n = int(match.group(1))

    if "product name" in query_lower or ("list" in query_lower and "product" in query_lower):
        return """
        SELECT ProductID, Name AS ProductName, ProductNumber, ListPrice, ProductSubcategoryID, ModifiedDate
        FROM Production.Product
        ORDER BY Name
        OFFSET 0 ROWS FETCH NEXT 20 ROWS ONLY;
        """, []

         # ---------------- Top-N Products ----------------
    if top_n and "product" in query_lower:
        return f"""
        SELECT TOP {top_n} p.ProductID, p.Name AS ProductName, p.ProductNumber, ROUND(SUM(sod.LineTotal),2) AS TotalSales
        FROM Sales.SalesOrderDetail sod
        JOIN Production.Product p ON sod.ProductID = p.ProductID
        GROUP BY p.ProductID, p.Name, p.ProductNumber
        ORDER BY TotalSales DESC;
        """, []

    # ---------------- Top-N Categories ----------------
    if top_n and "category" in query_lower and "sales" in query_lower:
        return f"""
        SELECT TOP {top_n} pc.ProductCategoryID, pc.Name AS CategoryName, ROUND(SUM(sod.LineTotal),2) AS TotalSales
        FROM Production.ProductCategory pc
        JOIN Production.ProductSubcategory psc ON pc.ProductCategoryID = psc.ProductCategoryID
        JOIN Production.Product p ON p.ProductSubcategoryID = psc.ProductSubcategoryID
        JOIN Sales.SalesOrderDetail sod ON sod.ProductID = p.ProductID
        GROUP BY pc.ProductCategoryID, pc.Name
        ORDER BY TotalSales DESC;
        """, []

    # ---------------- Top-N Subcategories ----------------
    if top_n and "subcategory" in query_lower and "sales" in query_lower:
        return f"""
        SELECT TOP {top_n} psc.ProductSubcategoryID, psc.Name AS SubcategoryName, psc.ProductCategoryID, ROUND(SUM(sod.LineTotal),2) AS TotalSales
        FROM Production.ProductSubcategory psc
        JOIN Production.Product p ON p.ProductSubcategoryID = psc.ProductSubcategoryID
        JOIN Sales.SalesOrderDetail sod ON sod.ProductID = p.ProductID
        GROUP BY psc.ProductSubcategoryID, psc.Name, psc.ProductCategoryID
        ORDER BY TotalSales DESC;
        """, []

    # ---------------- Top-N Customers ----------------
    if top_n and "customer" in query_lower and ("sales" in query_lower or "total" in query_lower or "order" in query_lower):
        return f"""
        SELECT TOP {top_n} c.CustomerID, c.PersonID, c.StoreID, c.TerritoryID, c.AccountNumber, ROUND(SUM(soh.SubTotal),2) AS TotalSales
        FROM Sales.SalesOrderHeader soh
        JOIN Sales.Customer c ON soh.CustomerID = c.CustomerID
        GROUP BY c.CustomerID, c.PersonID, c.StoreID, c.TerritoryID, c.AccountNumber
        ORDER BY TotalSales DESC;
        """, []

    # ---------------- Top-N Employees ----------------
    if top_n and "employee" in query_lower and ("sales" in query_lower or "order" in query_lower):
        return f"""
        SELECT TOP {top_n} e.BusinessEntityID,
               pp.FirstName + ' ' + pp.LastName AS EmployeeName,
               e.JobTitle, e.HireDate,
               COUNT(soh.SalesOrderID) AS OrdersHandled
        FROM HumanResources.Employee e
        JOIN Person.Person pp ON e.BusinessEntityID = pp.BusinessEntityID
        LEFT JOIN Sales.SalesOrderHeader soh ON soh.SalesPersonID = e.BusinessEntityID
        GROUP BY e.BusinessEntityID, pp.FirstName, pp.LastName, e.JobTitle, e.HireDate
        ORDER BY OrdersHandled DESC;
        """, []

    column, table, date_column = None, None, None
    if "sales" in query_lower or "order" in query_lower:
        column = "SubTotal"
        table = "Sales.SalesOrderHeader"
        date_column = "OrderDate"
        if "detail" in query_lower or "line" in query_lower:
            column = "LineTotal"
            table = "Sales.SalesOrderDetail"
            date_column = "DueDate"
    elif "product" in query_lower:
        column = "ListPrice"
        table = "Production.Product"
    elif "customer" in query_lower:
        column = "CustomerID"
        table = "Sales.Customer"
    elif "employee" in query_lower:
        column = "BusinessEntityID"
        table = "HumanResources.Employee"
    else:
        return None, []

    func = "SUM"
    if "avg" in query_lower or "average" in query_lower:
        func = "AVG"
    elif "max" in query_lower:
        func = "MAX"
    elif "min" in query_lower:
        func = "MIN"
    elif "count" in query_lower:
        func = "COUNT"

    if "year" in query_lower and date_column:
        return f"""
        SELECT YEAR({date_column}) AS Year, ROUND({func}({column}),2) AS Total
        FROM {table}
        GROUP BY YEAR({date_column})
        ORDER BY Year;
        """, []
    if "month" in query_lower and date_column:
        return f"""
        SELECT YEAR({date_column}) AS Year, MONTH({date_column}) AS Month, ROUND({func}({column}),2) AS Total
        FROM {table}
        GROUP BY YEAR({date_column}), MONTH({date_column})
        ORDER BY Year, Month;
        """, []

    return f"SELECT ROUND({func}({column}),2) AS Result FROM {table};", []

# --------------------------
# 6. EMPLOYEE DETAILS SQL
# --------------------------
def employee_details_sql():
    return """
    SELECT e.BusinessEntityID,
           pp.FirstName + ' ' + pp.LastName AS EmployeeName,
           e.JobTitle, e.HireDate,
           COUNT(soh.SalesOrderID) AS OrdersHandled
    FROM HumanResources.Employee e
    JOIN Person.Person pp ON e.BusinessEntityID = pp.BusinessEntityID
    LEFT JOIN Sales.SalesOrderHeader soh ON soh.SalesPersonID = e.BusinessEntityID
    GROUP BY e.BusinessEntityID, pp.FirstName, pp.LastName, e.JobTitle, e.HireDate
    ORDER BY e.BusinessEntityID;
    """, []

# --------------------------
# 7. DYNAMIC SEARCH SQL
# --------------------------
def build_conditions(table, columns, keywords):
    conds, params = [], []
    for kw in keywords:
        for col in columns:
            conds.append(f"UPPER([{col}]) LIKE ?")
            params.append(f"%{kw.upper()}%")
    return " OR ".join(conds), params

def search_all_info(query, tables_columns):
    query_lower = query.lower()
    doc = nlp(query_lower)
    keywords = [token.text for token in doc if token.is_alpha]

    intent = detect_intent(query)
    if intent == "employee":
        tables = ["HumanResources.Employee", "Person.Person", "Sales.SalesOrderHeader"]
    elif intent == "customer":
        tables = ["Sales.Customer", "Sales.SalesOrderHeader"]
    elif intent == "product":
        tables = ["Production.Product"]
    elif intent == "sales":
        tables = ["Sales.SalesOrderHeader", "Sales.SalesOrderDetail"]
    else:
        tables = list(tables_columns.keys())

    for table in tables:
        if table not in tables_columns:
            continue
        cols = tables_columns[table]
        if keywords:
            where_clause, params = build_conditions(table, cols, keywords)
            sql = f"SELECT TOP 20 * FROM {table} WHERE {where_clause};"
            return sql, params
        else:
            return f"SELECT TOP 20 * FROM {table};", []

    return "SELECT TOP 20 * FROM Production.Product;", []

# -------------------------- 8. INSERT / UPDATE / DELETE (FULL CRUD) ----------------
def dml_sql(query):
    q = query.lower()

    # ---------------- Production.Product FULL CRUD ----------------
    try:
        if "product" in q and "subcategory" not in q and "category" not in q:
            match_pid = re.search(r"productid\s+(\d+)", q)
            name = re.search(r"name\s+to\s+([\w\s]+)", q)
            number = re.search(r"productnumber\s+to\s+(\w+)", q)
            price = re.search(r"listprice\s+to\s+([\d\.]+)", q)

            # ---------- INSERT ----------
            if "insert" in q:
                name_match = re.search(r"name\s+([\w\s]+)", q)
                number_match = re.search(r"productnumber\s+(\w+)", q)
                price_match = re.search(r"listprice\s+([\d\.]+)", q)
                if name_match and number_match and price_match:
                    return """
                    INSERT INTO Production.Product
                    (Name, ProductNumber, MakeFlag, FinishedGoodsFlag, Color, SafetyStockLevel, ReorderPoint,
                     StandardCost, ListPrice, Size, SizeUnitMeasureCode, WeightUnitMeasureCode, Weight,
                     DaysToManufacture, ProductLine, Class, Style, ProductSubcategoryID, ProductModelID,
                     SellStartDate, SellEndDate, DiscontinuedDate, rowguid, ModifiedDate)
                    VALUES (?, ?, 1, 1, NULL, 0, 0, 0, ?, NULL, NULL, NULL, NULL,
                            0, NULL, NULL, NULL, NULL, NULL,
                            GETDATE(), NULL, NULL, NEWID(), GETDATE());
                    """, [name_match.group(1).title(), number_match.group(1).upper(), float(price_match.group(1))]

            # ---------- UPDATE ----------
            if "update" in q and match_pid:
                updates = []
                params = []
                if name: updates.append("Name=?"); params.append(name.group(1).title())
                if number: updates.append("ProductNumber=?"); params.append(number.group(1).upper())
                if price: updates.append("ListPrice=?"); params.append(float(price.group(1)))
                if updates:
                    params.append(int(match_pid.group(1)))
                    return f"UPDATE Production.Product SET {', '.join(updates)}, ModifiedDate=GETDATE() WHERE ProductID=?;", params

            # ---------- DELETE ----------
            if "delete" in q and match_pid:
                return "DELETE FROM Production.Product WHERE ProductID=?;", [int(match_pid.group(1))]

    except Exception as e:
        print("Product CRUD error:", e)


    # ---------------- Production.ProductCategory FULL CRUD ----------------
    try:
        if "category" in q and "subcategory" not in q:
            match_cid = re.search(r"(product)?categoryid\s+(\d+)", q)
            name = re.search(r"name\s+to\s+([\w\s]+)", q)

            # ---------- INSERT ----------
            if "insert" in q:
                name_match = re.search(r"name\s+([\w\s]+)", q)
                if name_match:
                    return "INSERT INTO Production.ProductCategory (Name, rowguid, ModifiedDate) VALUES (?, NEWID(), GETDATE());", [name_match.group(1).title()]

            # ---------- UPDATE ----------
            if "update" in q and match_cid:
                updates = []
                params = []
                if name: updates.append("Name=?"); params.append(name.group(1).title())
                if updates:
                    params.append(int(match_cid.group(2)))
                    return f"UPDATE Production.ProductCategory SET {', '.join(updates)}, ModifiedDate=GETDATE() WHERE ProductCategoryID=?;", params

            # ---------- DELETE ----------
            if "delete" in q and match_cid:
                return "DELETE FROM Production.ProductCategory WHERE ProductCategoryID=?;", [int(match_cid.group(2))]

    except Exception as e:
        print("ProductCategory CRUD error:", e)


    # ---------------- Production.ProductSubcategory FULL CRUD ----------------
    try:
        if "subcategory" in q:
            match_scid = re.search(r"(product)?subcategoryid\s+(\d+)", q)
            name = re.search(r"name\s+to\s+([\w\s]+)", q)
            catid = re.search(r"(product)?categoryid\s+to\s+(\d+)", q)

            # ---------- INSERT ----------
            if "insert" in q:
                name_match = re.search(r"name\s+([\w\s]+)", q)
                catid_match = re.search(r"(product)?categoryid\s+(\d+)", q)
                if name_match and catid_match:
                    return "INSERT INTO Production.ProductSubcategory (ProductCategoryID, Name, rowguid, ModifiedDate) VALUES (?, ?, NEWID(), GETDATE());", [int(catid_match.group(2)), name_match.group(1).title()]

            # ---------- UPDATE ----------
            if "update" in q and match_scid:
                updates = []
                params = []
                if name: updates.append("Name=?"); params.append(name.group(1).title())
                if catid: updates.append("ProductCategoryID=?"); params.append(int(catid.group(2)))
                if updates:
                    params.append(int(match_scid.group(2)))
                    return f"UPDATE Production.ProductSubcategory SET {', '.join(updates)}, ModifiedDate=GETDATE() WHERE ProductSubcategoryID=?;", params

            # ---------- DELETE ----------
            if "delete" in q and match_scid:
                return "DELETE FROM Production.ProductSubcategory WHERE ProductSubcategoryID=?;", [int(match_scid.group(2))]

    except Exception as e:
        print("ProductSubcategory CRUD error:", e)


    # ---------------- Sales.Customer FULL CRUD ----------------
    try:
        if "customer" in q:
            match_cid = re.search(r"customerid\s+(\d+)", q)
            personid = re.search(r"personid\s+to\s+(\d+)", q)
            storeid = re.search(r"storeid\s+to\s+(\d+)", q)
            territoryid = re.search(r"territoryid\s+to\s+(\d+)", q)
            account = re.search(r"accountnumber\s+to\s+(\w+)", q)

            # ---------- INSERT ----------
            if "insert" in q:
                pid_match = re.search(r"personid\s+(\d+)", q)
                store_match = re.search(r"storeid\s+(\d+)", q)
                territory_match = re.search(r"territoryid\s+(\d+)", q)
                account_match = re.search(r"accountnumber\s+(\w+)", q)
                return "INSERT INTO Sales.Customer (PersonID, StoreID, TerritoryID, AccountNumber, rowguid, ModifiedDate) VALUES (?, ?, ?, ?, NEWID(), GETDATE());", [
                    int(pid_match.group(1)) if pid_match else None,
                    int(store_match.group(1)) if store_match else None,
                    int(territory_match.group(1)) if territory_match else None,
                    account_match.group(1).upper() if account_match else None
                ]

            # ---------- UPDATE ----------
            if "update" in q and match_cid:
                updates = []
                params = []
                if personid: updates.append("PersonID=?"); params.append(int(personid.group(1)))
                if storeid: updates.append("StoreID=?"); params.append(int(storeid.group(1)))
                if territoryid: updates.append("TerritoryID=?"); params.append(int(territoryid.group(1)))
                if account: updates.append("AccountNumber=?"); params.append(account.group(1).upper())
                if updates:
                    params.append(int(match_cid.group(1)))
                    return f"UPDATE Sales.Customer SET {', '.join(updates)}, ModifiedDate=GETDATE() WHERE CustomerID=?;", params

            # ---------- DELETE ----------
            if "delete" in q and match_cid:
                return "DELETE FROM Sales.Customer WHERE CustomerID=?;", [int(match_cid.group(1))]

    except Exception as e:
        print("Customer CRUD error:", e)


    # ---------------- SalesOrderHeader FULL CRUD ----------------
    try:
        if "salesorderheader" in q:
            match_oid = re.search(r"orderid\s+(\d+)", q)
            custid = re.search(r"customerid\s+to\s+(\d+)", q)

            # ---------- INSERT ----------
            if "insert" in q:
                custid_match = re.search(r"customerid\s+(\d+)", q)
                return "INSERT INTO Sales.SalesOrderHeader (CustomerID, OrderDate, ModifiedDate) VALUES (?, GETDATE(), GETDATE());", [
                    int(custid_match.group(1)) if custid_match else None
                ]

            # ---------- UPDATE ----------
            if "update" in q and match_oid and custid:
                return "UPDATE Sales.SalesOrderHeader SET CustomerID=?, ModifiedDate=GETDATE() WHERE SalesOrderID=?;", [int(custid.group(1)), int(match_oid.group(1))]

            # ---------- DELETE ----------
            if "delete" in q and match_oid:
                return "DELETE FROM Sales.SalesOrderHeader WHERE SalesOrderID=?;", [int(match_oid.group(1))]

    except Exception as e:
        print("SalesOrderHeader CRUD error:", e)


    # ---------------- SalesOrderDetail FULL CRUD ----------------
    try:
        if "salesorderdetail" in q:
            match_oid = re.search(r"salesorderdetailid\s+(\d+)", q)
            match_pid = re.search(r"productid\s+(\d+)", q)
            match_qty = re.search(r"qty\s+to\s+(\d+)", q)

            # ---------- INSERT ----------
            if "insert" in q and match_oid and match_pid:
                qty_match = re.search(r"qty\s+(\d+)", q)
                return "INSERT INTO Sales.SalesOrderDetail (SalesOrderID, ProductID, OrderQty, ModifiedDate) VALUES (?, ?, ?, GETDATE());", [
                    int(match_oid.group(1)), int(match_pid.group(1)), int(qty_match.group(1)) if qty_match else 1
                ]

            # ---------- UPDATE ----------
            if "update" in q and match_oid and match_qty:
                return "UPDATE Sales.SalesOrderDetail SET OrderQty=?, ModifiedDate=GETDATE() WHERE SalesOrderDetailID=?;", [int(match_qty.group(1)), int(match_oid.group(1))]

            # ---------- DELETE ----------
            if "delete" in q and match_oid:
                return "DELETE FROM Sales.SalesOrderDetail WHERE SalesOrderDetailID=?;", [int(match_oid.group(1))]

    except Exception as e:
        print("SalesOrderDetail CRUD error:", e)


    # ---------------- Person.Person ----------------
    try:
        if "person" in q:
            match_pid = re.search(r"businessentityid\s+(\d+)", q)
            match_fname = re.search(r"firstname\s+to\s+(\w+)", q)
            match_lname = re.search(r"lastname\s+to\s+(\w+)", q)
            if "insert" in q:
                fname_match = re.search(r"firstname\s+(\w+)", q)
                lname_match = re.search(r"lastname\s+(\w+)", q)
                if fname_match and lname_match:
                    return "INSERT INTO Person.Person (FirstName, LastName, rowguid, ModifiedDate) VALUES (?, ?, NEWID(), GETDATE());", [fname_match.group(1).title(), lname_match.group(1).title()]
            if "update" in q and match_pid:
                updates = []
                params = []
                if match_fname:
                    updates.append("FirstName=?")
                    params.append(match_fname.group(1).title())
                if match_lname:
                    updates.append("LastName=?")
                    params.append(match_lname.group(1).title())
                if updates:
                    params.append(int(match_pid.group(1)))
                    return f"UPDATE Person.Person SET {', '.join(updates)}, ModifiedDate=GETDATE() WHERE BusinessEntityID=?;", params
            if "delete" in q and match_pid:
                return "DELETE FROM Person.Person WHERE BusinessEntityID=?;", [int(match_pid.group(1))]
    except:
        pass

    # ---------------- HumanResources.Employee FULL CRUD ----------------
    try:
        if "employee" in q:
            match_eid = re.search(r"businessentityid\s+(\d+)", q)
            match_job = re.search(r"jobtitle\s+to\s+(.+)", q)
            match_hire = re.search(r"hiredate\s+to\s+(\d{4}-\d{2}-\d{2})", q)

            # INSERT
            if "insert" in q:
                fname_match = re.search(r"firstname\s+(\w+)", q)
                lname_match = re.search(r"lastname\s+(\w+)", q)
                job_match = re.search(r"jobtitle\s+(.+)", q)
                if fname_match and lname_match and job_match:
                    return """
                    DECLARE @id INT = (SELECT ISNULL(MAX(BusinessEntityID),0)+1 FROM HumanResources.Employee);
                    INSERT INTO Person.Person (FirstName, LastName, rowguid, ModifiedDate)
                    VALUES (?, ?, NEWID(), GETDATE());
                    INSERT INTO HumanResources.Employee (BusinessEntityID, JobTitle, HireDate, ModifiedDate)
                    VALUES (@id, ?, GETDATE(), GETDATE());
                    """, [fname_match.group(1).title(), lname_match.group(1).title(), job_match.group(1).title()]

            # UPDATE
            if "update" in q and match_eid:
                updates = []
                params = []
                if match_job: updates.append("JobTitle=?"); params.append(match_job.group(1).title())
                if match_hire: updates.append("HireDate=?"); params.append(match_hire.group(1))
                if updates:
                    params.append(int(match_eid.group(1)))
                    return f"UPDATE HumanResources.Employee SET {', '.join(updates)}, ModifiedDate=GETDATE() WHERE BusinessEntityID=?;", params

            # DELETE
            if "delete" in q and match_eid:
                return "DELETE FROM HumanResources.Employee WHERE BusinessEntityID=?;", [int(match_eid.group(1))]

    except Exception as e:
        print("Employee CRUD error:", e)

    return None, []
# --------------------------
# 9. MAIN SQL GENERATOR
# --------------------------
def generate_sql(query):
    intent = detect_intent(query)

    if intent in ["insert", "update", "delete"]:
        return dml_sql(query)
    if intent == "aggregate" or intent in ["category", "product"]:
        return aggregate_sql(query)
    if intent == "employee":
        return employee_details_sql()
    return search_all_info(query, tables_columns)

# --------------------------
# 10. CHAT LOOP
# --------------------------
print("\n✨ AdventureWorks NLP Chatbot with FULL CRUD (SAFE) ✨\n")

def process_query(user_input):
    sql, params = generate_sql(user_input)

    if sql is None:
        return {"error": "Could not understand query"}

    if params:
        cursor.execute(sql, params)
    else:
        cursor.execute(sql)

    if sql.strip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
        conn.commit()
        return {"message": "Database updated successfully"}

    rows = cursor.fetchall()
    cols = [c[0] for c in cursor.description]
    return {
        "columns": cols,
        "rows": [list(row) for row in rows]
    }
