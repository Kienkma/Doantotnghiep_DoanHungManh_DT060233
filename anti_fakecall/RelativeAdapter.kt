package com.example.anti_fakecall

import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.TextView
import androidx.recyclerview.widget.RecyclerView

data class Relative(val name: String, val phone: String, val hasSample: Boolean)

class RelativeAdapter(private val onDelete: (Relative) -> Unit) : RecyclerView.Adapter<RelativeAdapter.Holder>() {
    private var items: List<Relative> = emptyList()

    class Holder(view: View) : RecyclerView.ViewHolder(view) {
        val name: TextView = view.findViewById(R.id.tvRelName)
        val phone: TextView = view.findViewById(R.id.tvRelPhone)
        val sample: TextView = view.findViewById(R.id.tvRelSample)
        val delete: Button = view.findViewById(R.id.btnDeleteRel)
    }

    fun submit(list: List<Relative>) {
        items = list
        notifyDataSetChanged()
    }

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): Holder =
        Holder(LayoutInflater.from(parent.context).inflate(R.layout.item_relative, parent, false))

    override fun onBindViewHolder(holder: Holder, position: Int) {
        val item = items[position]
        holder.name.text = item.name
        holder.phone.text = item.phone
        holder.sample.setText(if (item.hasSample) R.string.sample_yes else R.string.sample_no)
        holder.delete.setOnClickListener { onDelete(item) }
    }

    override fun getItemCount(): Int = items.size
}
