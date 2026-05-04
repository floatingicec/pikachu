import { DataTypes, Model, Optional } from 'sequelize';
import sequelize from '../config/database';

interface CartItemAttributes {
  id: string;
  userId: string;
  menuItemId: string;
  restaurantId: string;
  quantity: number;
  selectedOptions?: object;
  specialInstructions?: string;
}

interface CartItemCreationAttributes extends Optional<CartItemAttributes, 'id' | 'selectedOptions' | 'specialInstructions'> {}

class CartItem extends Model<CartItemAttributes, CartItemCreationAttributes> implements CartItemAttributes {
  public id!: string;
  public userId!: string;
  public menuItemId!: string;
  public restaurantId!: string;
  public quantity!: number;
  public selectedOptions?: object;
  public specialInstructions?: string;
}

CartItem.init(
  {
    id: {
      type: DataTypes.UUID,
      defaultValue: DataTypes.UUIDV4,
      primaryKey: true,
    },
    userId: {
      type: DataTypes.UUID,
      allowNull: false,
      field: 'user_id',
      references: {
        model: 'users',
        key: 'id',
      },
    },
    menuItemId: {
      type: DataTypes.UUID,
      allowNull: false,
      field: 'menu_item_id',
      references: {
        model: 'menu_items',
        key: 'id',
      },
    },
    restaurantId: {
      type: DataTypes.UUID,
      allowNull: false,
      field: 'restaurant_id',
      references: {
        model: 'restaurants',
        key: 'id',
      },
    },
    quantity: {
      type: DataTypes.INTEGER,
      allowNull: false,
      defaultValue: 1,
    },
    selectedOptions: {
      type: DataTypes.JSONB,
      allowNull: true,
      field: 'selected_options',
    },
    specialInstructions: {
      type: DataTypes.STRING(500),
      allowNull: true,
      field: 'special_instructions',
    },
  },
  {
    sequelize,
    modelName: 'CartItem',
    tableName: 'cart_items',
    timestamps: true,
    underscored: true,
  }
);

export default CartItem;
