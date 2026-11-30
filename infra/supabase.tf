variable "supabase_pooler_ipv4_cidrs" {
  description = "IPv4 CIDRs for the Supabase session pooler."
  type        = set(string)
}

resource "aws_vpc_security_group_egress_rule" "supabase_postgres" {
  for_each = var.supabase_pooler_ipv4_cidrs

  security_group_id = aws_security_group.demo.id
  description       = "PostgreSQL to the Supabase session pooler"
  cidr_ipv4         = each.value
  ip_protocol       = "tcp"
  from_port         = 5432
  to_port           = 5432
}